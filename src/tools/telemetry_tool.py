import os
import re
from typing import Dict, Any, List, Optional, Tuple
from pathlib import Path
import pandas as pd
from pydantic import BaseModel, Field

REQUIRED_TELEMETRY_COLUMNS = {"phase", "gs_kts", "alt_ft", "ias_kts", "touchdown_g"}
MIN_TELEMETRY_ROWS = 2

KNOWN_FLIGHT_PHASES = {
    "TAXI", "TAXI_OUT", "TAXI_IN", "PUSHBACK", "TAKEOFF", "CLIMB",
    "CRUISE", "DESCENT", "APPROACH", "FINAL", "TOUCHDOWN", "LANDING",
    "GO_AROUND", "PARKED", "GATE",
}

BINARY_MAGIC_SIGNATURES: List[Tuple[bytes, str]] = [
    (b"%PDF-", "PDF 文件"),
    (b"\x89PNG\r\n\x1a\n", "PNG 圖片"),
    (b"\xff\xd8\xff", "JPEG 圖片"),
    (b"GIF8", "GIF 圖片"),
    (b"PK\x03\x04", "ZIP / XLSX / DOCX 壓縮封裝檔"),
    (b"MZ", "Windows 執行檔"),
    (b"\x7fELF", "ELF 二進位檔"),
]

ROUTES_CSV_SIGNATURES = [
    {"flight number", "dept. airport(icao)", "arr. airport(icao)"},
    {"flight_number", "dep", "arr"},
    {"routenumber", "departureicao", "arrivalicao"},
]


class TelemetryInput(BaseModel):
    csv_path: Optional[str] = Field(None, description="飛行紀錄檔路徑")
    file_path: Optional[str] = Field(None, description="飛行紀錄檔路徑 (別名)")
    aircraft_type: str = Field("B78X", description="機型")

    def get_path(self) -> str:
        return self.csv_path or self.file_path or ""


class TelemetryViolation(BaseModel):
    phase: str
    item: str
    standard: str
    peak_value: str
    timestamp: str
    severity: str
    deduction: int


class TelemetryOutput(BaseModel):
    success: bool
    is_passed: bool
    score: int
    touchdown_g: float
    violations: List[Dict[str, Any]]
    critical_failures: List[str]
    summary: str
    status: str = "SUCCESS"
    data_sufficient: bool = True
    is_valid_telemetry: bool = True
    missing_fields: List[str] = Field(default_factory=list)


def _resolve_telemetry_path(actual_path: str) -> Optional[Path]:
    """Resolves a telemetry path strictly confined to DATA_DIR or DATA_DIR/uploads."""
    if not actual_path:
        return None
    from src.config import config

    allowed_roots = [
        config.DATA_DIR.resolve(),
        (config.DATA_DIR / "uploads").resolve(),
    ]
    cand = Path(actual_path)

    def _is_confined(resolved_path: Path) -> bool:
        for root in allowed_roots:
            try:
                if resolved_path.is_relative_to(root):
                    return True
            except ValueError:
                continue
        return False

    try:
        if cand.is_absolute():
            resolved = cand.resolve()
            if _is_confined(resolved) and resolved.exists() and resolved.is_file():
                return resolved
            return None

        for base in (config.DATA_DIR, config.DATA_DIR / "uploads"):
            for candidate in (base / actual_path, base / cand.name):
                resolved = candidate.resolve()
                if _is_confined(resolved) and resolved.exists() and resolved.is_file():
                    return resolved
    except (OSError, RuntimeError):
        return None
    return None


def _build_rejected_response(
    status: str,
    headline: str,
    reason_list: List[str],
    missing_fields: Optional[List[str]] = None,
    detected_columns: Optional[List[str]] = None,
    file_label: str = "",
) -> Dict[str, Any]:
    missing = missing_fields or []
    detail_lines = "\n".join(f"  - {r}" for r in reason_list)
    col_info = (
        f"• 偵測到之欄位：`{', '.join(detected_columns)}`\n"
        if detected_columns
        else ""
    )
    summary = (
        f"{headline}\n"
        f"{f'• 檔案：`{file_label}`' + chr(10) if file_label else ''}"
        f"{col_info}"
        f"• 評定結果：❌ 拒絕審查（未通過檔案辨識與資料檢核，不可判定為合格）\n"
        f"• 診斷說明：\n{detail_lines}\n\n"
        f"💡 **正確黑盒子遙測 CSV 格式要求**：\n"
        f"  必須為 UTF-8 純文字 `.csv` 檔，包含欄位 `timestamp, phase, ias_kts, gs_kts, alt_ft, touchdown_g`，"
        f"並含有至少 {MIN_TELEMETRY_ROWS} 筆有效民航飛行階段與接地紀錄（可自側邊欄下載 `sample_flight_pass.csv` 作為範本）。"
    )
    return {
        "success": False,
        "status": status,
        "data_sufficient": False,
        "is_valid_telemetry": False,
        "is_passed": False,
        "score": 0,
        "touchdown_g": 0.0,
        "violations": [],
        "critical_failures": list(reason_list),
        "missing_fields": missing,
        "detected_columns": detected_columns or [],
        "error": "; ".join(reason_list),
        "summary": summary,
        "summary_text": summary,
    }


def validate_telemetry_file(file_path: str) -> Dict[str, Any]:
    """
    Validates whether a file is a genuine, well-formed, physically plausible
    BRVA flight telemetry blackbox CSV before any scoring occurs.
    Detects wrong extensions, disguised binary/JSON/HTML/XML files,
    unrelated CSV schemas (e.g. Routes CSV), missing columns, invalid flight phases,
    and physically impossible values.
    """
    actual_path = (file_path or "").strip()
    if not actual_path:
        return _build_rejected_response(
            status="INSUFFICIENT_DATA",
            headline="⚠️ **資料不足，無法判定合格 (INSUFFICIENT DATA)**",
            reason_list=["未指定或上傳黑盒子 CSV 遙測檔案路徑"],
            file_label="未提供",
        )

    target_path = _resolve_telemetry_path(actual_path)
    if target_path is None:
        return {
            "success": False,
            "status": "FILE_NOT_FOUND",
            "data_sufficient": False,
            "is_valid_telemetry": False,
            "is_passed": False,
            "score": 0,
            "touchdown_g": 0.0,
            "violations": [],
            "critical_failures": [f"找不到遙測檔案 '{actual_path}'"],
            "missing_fields": [],
            "error": f"Telemetry file '{actual_path}' not found on disk.",
            "summary": f"⚠️ 檔案不存在或資料不足：找不到黑盒子遙測檔案 `{actual_path}`，無法判定合格。",
        }

    # 1. Extension Check
    suffix = target_path.suffix.lower()
    if suffix != ".csv":
        return _build_rejected_response(
            status="INVALID_FILE_TYPE",
            headline="❌ **檔案格式不符：非黑盒子遙測 CSV 檔 (INVALID FILE TYPE)**",
            reason_list=[f"偵測到副檔名為 `{suffix or '(無副檔名)'}`，系統僅接受 `.csv` 格式之飛行黑盒子遙測檔案"],
            file_label=target_path.name,
        )

    # 2. File size cap + Magic-byte / Binary / Disguised Format Check
    MAX_TELEMETRY_BYTES = 10 * 1024 * 1024  # 10 MB
    try:
        file_size = target_path.stat().st_size
        if file_size > MAX_TELEMETRY_BYTES:
            return _build_rejected_response(
                status="FILE_TOO_LARGE",
                headline="❌ **檔案過大 (FILE TOO LARGE)**",
                reason_list=["黑盒子遙測檔案大小超過 10 MB 上限"],
                file_label=target_path.name,
            )
        raw_bytes = target_path.read_bytes()
    except Exception:
        return _build_rejected_response(
            status="PARSE_ERROR",
            headline="❌ **檔案讀取失敗 (READ ERROR)**",
            reason_list=["無法讀取指定的遙測檔案內容"],
            file_label=target_path.name,
        )

    if len(raw_bytes) == 0:
        return _build_rejected_response(
            status="INSUFFICIENT_DATA",
            headline="⚠️ **資料不足，無法判定合格 (INSUFFICIENT DATA)**",
            reason_list=["檔案內容為空 (0 bytes)"],
            file_label=target_path.name,
        )

    head_bytes = raw_bytes[:4096]
    for sig, sig_label in BINARY_MAGIC_SIGNATURES:
        if head_bytes.startswith(sig):
            return _build_rejected_response(
                status="INVALID_FILE_TYPE",
                headline="❌ **偵測到偽裝副檔名之非 CSV 檔案 (INVALID FILE TYPE)**",
                reason_list=[f"檔案標頭實為 `{sig_label}` 二進位資料，並非純文字 CSV 遙測檔"],
                file_label=target_path.name,
            )

    if b"\x00" in head_bytes:
        return _build_rejected_response(
            status="INVALID_FILE_TYPE",
            headline="❌ **偵測到二進位位元組，非純文字 CSV (INVALID FILE TYPE)**",
            reason_list=["檔案內含二進位 Null Bytes，可能為損毀檔或非文字格式"],
            file_label=target_path.name,
        )

    try:
        text_preview = head_bytes.decode("utf-8-sig").lstrip()
    except UnicodeDecodeError:
        try:
            text_preview = head_bytes.decode("cp950").lstrip()
        except UnicodeDecodeError:
            return _build_rejected_response(
                status="INVALID_FILE_TYPE",
                headline="❌ **文字編碼無法解析，非有效文字 CSV (INVALID FILE TYPE)**",
                reason_list=["檔案無法以 UTF-8 或繁體中文文字編碼解讀，請確認是否為正確的純文字 CSV 遙測紀錄"],
                file_label=target_path.name,
            )

    t_low = text_preview.lower()
    if text_preview.startswith("{") or text_preview.startswith("["):
        return _build_rejected_response(
            status="INVALID_FILE_TYPE",
            headline="❌ **偵測到 JSON 內容而非 CSV 遙測檔 (INVALID FILE TYPE)**",
            reason_list=["檔案內容為 JSON 結構，並非逗號分隔之飛行黑盒子 CSV"],
            file_label=target_path.name,
        )
    if t_low.startswith("<!doctype") or t_low.startswith("<html") or t_low.startswith("<?xml"):
        return _build_rejected_response(
            status="INVALID_FILE_TYPE",
            headline="❌ **偵測到 HTML / XML 網頁文件而非 CSV 遙測檔 (INVALID FILE TYPE)**",
            reason_list=["檔案內容為 HTML 或 XML 標記文件，並非飛行黑盒子遙測 CSV"],
            file_label=target_path.name,
        )

    # 3. Parse CSV & Inspect Schema
    try:
        df = pd.read_csv(target_path)
    except Exception as e:
        return _build_rejected_response(
            status="PARSE_ERROR",
            headline="❌ **CSV 格式解析失敗 (PARSE ERROR)**",
            reason_list=[f"CSV 語法損毀或格式錯誤：{e}"],
            file_label=target_path.name,
        )

    df.columns = [str(c).strip().lower() for c in df.columns]
    col_set = set(df.columns)

    # Recognize known unrelated EVA CSVs (e.g. Routes CSV)
    for route_sig in ROUTES_CSV_SIGNATURES:
        if route_sig.issubset(col_set):
            return _build_rejected_response(
                status="INVALID_TELEMETRY_SCHEMA",
                headline="❌ **檔案辨識結果：此為「航網排班表 (Routes CSV)」，非黑盒子遙測檔**",
                reason_list=[
                    "系統辨識此檔案欄位屬於長榮虛擬航空「航網班次資料庫」，不包含時序遙測、空速與接地過載數據，因此拒絕進行黑盒子評分。"
                ],
                missing_fields=sorted(REQUIRED_TELEMETRY_COLUMNS),
                detected_columns=list(df.columns),
                file_label=target_path.name,
            )

    missing_cols = sorted(REQUIRED_TELEMETRY_COLUMNS - col_set)
    overlap_cols = REQUIRED_TELEMETRY_COLUMNS & col_set

    # Completely unrelated CSV (0 telemetry columns matched) vs partial telemetry CSV (insufficient data)
    if not overlap_cols:
        return _build_rejected_response(
            status="INVALID_TELEMETRY_SCHEMA",
            headline="❌ **非有效飛行黑盒子遙測檔：欄位完全不符 (INVALID TELEMETRY SCHEMA)**",
            reason_list=[
                f"檔案缺少所有必要遙測欄位：{', '.join(missing_cols)}",
                "此 CSV 與民航黑盒子遙測規格無關，請確認是否上傳錯誤檔案。",
            ],
            missing_fields=missing_cols,
            detected_columns=list(df.columns),
            file_label=target_path.name,
        )

    if missing_cols:
        return _build_rejected_response(
            status="INSUFFICIENT_DATA",
            headline="⚠️ **資料不足，無法判定合格 (INSUFFICIENT DATA)**",
            reason_list=[f"缺少必要遙測欄位：{', '.join(missing_cols)}"],
            missing_fields=missing_cols,
            detected_columns=list(df.columns),
            file_label=target_path.name,
        )

    if len(df) < MIN_TELEMETRY_ROWS:
        return _build_rejected_response(
            status="INSUFFICIENT_DATA",
            headline="⚠️ **資料不足，無法判定合格 (INSUFFICIENT DATA)**",
            reason_list=[f"有效時序樣本僅 {len(df)} 筆（至少需要 {MIN_TELEMETRY_ROWS} 筆方能進行滑動視窗與航段檢核）"],
            file_label=target_path.name,
        )

    # 4. Flight Phase Domain Vocabulary Validation
    phase_series = df["phase"].dropna().astype(str).str.strip().str.upper()
    non_empty_phases = phase_series[phase_series != ""]
    if non_empty_phases.empty:
        return _build_rejected_response(
            status="INSUFFICIENT_DATA",
            headline="⚠️ **資料不足，無法判定合格 (INSUFFICIENT DATA)**",
            reason_list=["`phase` 飛行階段欄位全為空值"],
            file_label=target_path.name,
        )

    def _is_valid_phase(val: str) -> bool:
        return any(kp in val for kp in KNOWN_FLIGHT_PHASES)

    valid_phase_mask = non_empty_phases.apply(_is_valid_phase)
    valid_phase_ratio = float(valid_phase_mask.mean())
    if int(valid_phase_mask.sum()) == 0 or valid_phase_ratio < 0.5:
        sample_vals = ", ".join(non_empty_phases.unique()[:4].tolist())
        return _build_rejected_response(
            status="INVALID_TELEMETRY_SCHEMA",
            headline="❌ **非有效飛行黑盒子遙測檔：飛行階段欄位異常 (INVALID PHASE VALUES)**",
            reason_list=[
                f"`phase` 欄位值（如 `{sample_vals}`）不符合民航飛行階段標準（`TAXI_OUT`, `TAKEOFF`, `CLIMB`, `CRUISE`, `DESCENT`, `APPROACH`, `TOUCHDOWN`, `TAXI_IN`）"
            ],
            file_label=target_path.name,
        )

    # 5. Numeric Coercion & Physical Plausibility Check
    for num_col in ("gs_kts", "alt_ft", "ias_kts", "touchdown_g"):
        df[num_col] = pd.to_numeric(df[num_col], errors="coerce")

    insufficiency_reasons: List[str] = []
    for num_col in ("gs_kts", "alt_ft", "ias_kts", "touchdown_g"):
        if df[num_col].dropna().empty:
            insufficiency_reasons.append(f"`{num_col}` 欄位無有效數值紀錄")

    if insufficiency_reasons:
        return _build_rejected_response(
            status="INSUFFICIENT_DATA",
            headline="⚠️ **資料不足，無法判定合格 (INSUFFICIENT DATA)**",
            reason_list=insufficiency_reasons,
            file_label=target_path.name,
        )

    physical_errors: List[str] = []
    if (df["gs_kts"].dropna() < -5).any() or (df["gs_kts"].dropna() > 800).any():
        physical_errors.append(f"`gs_kts` 地速出現不合理物理數值（範圍應為 0~800 kts）")
    if (df["ias_kts"].dropna() < -5).any() or (df["ias_kts"].dropna() > 800).any():
        physical_errors.append(f"`ias_kts` 空速出現不合理物理數值（範圍應為 0~800 KIAS）")
    if (df["alt_ft"].dropna() < -1500).any() or (df["alt_ft"].dropna() > 65000).any():
        physical_errors.append(f"`alt_ft` 高度出現不合理物理數值（範圍應為 -1,500~65,000 ft）")
    if (df["touchdown_g"].dropna() <= 0).any() or (df["touchdown_g"].dropna() > 15.0).any():
        physical_errors.append(f"`touchdown_g` 垂直過載出現不合理物理數值（範圍應為 0.1~15.0 G）")

    if physical_errors:
        return _build_rejected_response(
            status="INVALID_TELEMETRY_DATA",
            headline="❌ **遙測數據超出民航物理合理範圍 (INVALID TELEMETRY DATA)**",
            reason_list=physical_errors,
            file_label=target_path.name,
        )

    # 6. Touchdown Event Sufficiency Check
    td_phase_mask = df["phase"].astype(str).str.contains("TOUCHDOWN|LANDING", case=False, na=False)
    touchdown_rows = df[df["touchdown_g"].notnull() & (td_phase_mask | (df["touchdown_g"] > 1.0))]
    if touchdown_rows.empty:
        return _build_rejected_response(
            status="INSUFFICIENT_DATA",
            headline="⚠️ **資料不足，無法判定合格 (INSUFFICIENT DATA)**",
            reason_list=["缺乏接地階段 (`TOUCHDOWN` / `LANDING`) 或有效接地過載 (`touchdown_g`) 紀錄"],
            file_label=target_path.name,
        )

    return {
        "is_valid_telemetry": True,
        "status": "VALID",
        "path": str(target_path),
        "file_name": target_path.name,
        "row_count": len(df),
        "phases_detected": sorted(non_empty_phases.unique().tolist()),
        "dataframe": df,
        "touchdown_rows": touchdown_rows,
    }


def analyze_flight_telemetry(
    file_path: Optional[str] = None,
    aircraft_type: str = "B78X",
    csv_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Deterministic telemetry audit parser using Pandas.
    Validates file authenticity, schema, aviation phases, physical sanity, and data sufficiency
    before auditing:
    1. Taxi speed (<= 26 kts with >= 2s rolling window persistence).
    2. Below 10,000 ft airspeed (< 250 KIAS).
    3. Touchdown vertical G-load (<= 1.6G hard-landing limit).
    """
    actual_path = (csv_path or file_path or "").strip()
    validation = validate_telemetry_file(actual_path)
    if not validation.get("is_valid_telemetry"):
        return validation

    df: pd.DataFrame = validation["dataframe"]
    touchdown_rows: pd.DataFrame = validation["touchdown_rows"]

    violations: List[Dict[str, Any]] = []
    critical_failures: List[str] = []

    # 1. Audit Taxi Speed (Taxi <= 26 kts)
    taxi_mask = df["phase"].astype(str).str.contains("TAXI", case=False, na=False)
    taxi_df = df[taxi_mask].copy()

    if not taxi_df.empty:
        overspeed = taxi_df["gs_kts"] > 26.0
        persistent_overspeed = overspeed & (overspeed.shift(1, fill_value=False) | overspeed.shift(-1, fill_value=False))

        if persistent_overspeed.any():
            viol_rows = taxi_df[persistent_overspeed]
            peak_gs = round(float(viol_rows["gs_kts"].max()), 1)
            first_time = str(viol_rows.iloc[0].get("timestamp", "00:00:00"))
            violations.append({
                "phase": "TAXI",
                "item": "地面滑行超速",
                "standard": "直線滑行不得超過 26 節",
                "peak_value": f"{peak_gs} kts",
                "timestamp": first_time,
                "severity": "WARNING",
                "deduction": 5,
            })

    # 2. Audit FL100 Airspeed (Alt < 10,000 ft -> IAS < 250 KIAS)
    fl100_mask = (df["alt_ft"] < 10000) & (df["alt_ft"] > 1500) & (~taxi_mask)
    fl100_df = df[fl100_mask].copy()

    if not fl100_df.empty:
        speed_viol = fl100_df["ias_kts"] >= 250.0
        persistent_speed_viol = speed_viol & (speed_viol.shift(1, fill_value=False) | speed_viol.shift(-1, fill_value=False))
        if persistent_speed_viol.any():
            viol_rows = fl100_df[persistent_speed_viol]
            peak_ias = round(float(viol_rows["ias_kts"].max()), 1)
            first_time = str(viol_rows.iloc[0].get("timestamp", "00:00:00"))
            violations.append({
                "phase": "CLIMB/DESCENT",
                "item": "一萬呎以下空速超標",
                "standard": "FL100 以下速度限制 < 250 KIAS",
                "peak_value": f"{peak_ias} KIAS",
                "timestamp": first_time,
                "severity": "WARNING",
                "deduction": 10,
            })

    # 3. Audit Touchdown G-Force (<= 1.6G)
    touchdown_g = round(float(touchdown_rows["touchdown_g"].max()), 2)
    if touchdown_g > 1.60:
        critical_failures.append(
            f"硬著陸 (Hard Landing)：接地垂直過載達 {touchdown_g}G（法定上限 ≤ 1.6G）。觸發實操考核一票否決淘汰條款！"
        )

    # Overall scoring (Base 100)
    total_deductions = sum(v.get("deduction", 0) for v in violations)
    final_score = max(0, 100 - total_deductions)
    is_passed = (len(critical_failures) == 0) and (final_score >= 80)

    summary = (
        f"飛行黑盒子遙測審查結果（檔案：`{validation['file_name']}` · 共 {validation['row_count']} 筆有效時序）：\n"
        f"• 檔案辨識：✅ 已通過黑盒子格式、航段語意與物理數據合理性檢核\n"
        f"• 評定結果：{'✅ 合格 (PASS)' if is_passed else '❌ 不合格 (FAIL)'}\n"
        f"• 總考核得分：{final_score} / 100 分\n"
        f"• 接地垂直過載：{touchdown_g}G ({'合規 ≤1.6G' if touchdown_g <= 1.60 else '⚠️ 超標硬著陸'})\n"
    )
    if critical_failures:
        summary += "• 致命一票否決項：\n  " + "\n  ".join(critical_failures) + "\n"
    if violations:
        summary += "• 違規紀錄清單：\n"
        for v in violations:
            summary += f"  - [{v['timestamp']}] {v['item']}：觀測值 {v['peak_value']} (標準: {v['standard']})，扣 {v['deduction']} 分\n"

    return {
        "success": True,
        "status": "SUCCESS",
        "data_sufficient": True,
        "is_valid_telemetry": True,
        "is_passed": is_passed,
        "score": final_score,
        "touchdown_g": touchdown_g,
        "violations": violations,
        "critical_failures": critical_failures,
        "missing_fields": [],
        "row_count": validation["row_count"],
        "summary": summary,
    }
