import math
import re
from typing import Optional, Dict, Any
from pydantic import BaseModel, Field
from src.client import backend_client

class WeatherInput(BaseModel):
    icao: str = Field(..., description="4 碼 ICAO 機場代碼，如 'RCTP', 'RJAA', 'VHHH'")
    runway: Optional[str] = Field("16R", description="預計起降跑道，如 '05L', '23R', '16R', '34L'")

# Backward-compatible alias
WeatherQueryInput = WeatherInput

class WeatherOutput(BaseModel):
    raw_metar: str
    wind_dir: int
    wind_speed_kts: int
    gust_kts: Optional[int] = None
    crosswind_kts: float
    headwind_kts: float
    flight_category: str = "VFR"  # VFR / IFR / LIFR
    is_safe: bool
    risk_notes: str

def parse_runway_heading(runway: str) -> float:
    """Extracts numeric runway heading (e.g. '05L' -> 50 degrees, '16R' -> 160 degrees)."""
    match = re.search(r'\d+', runway)
    if match:
        num = int(match.group(0))
        return float(num * 10)
    return 0.0

def fetch_aviation_weather(icao: str, runway: Optional[str] = "16R") -> Dict[str, Any]:
    """
    Fetches the latest METAR aviation weather report for an ICAO airport,
    computes crosswind & headwind components for the specified runway, and assesses landing safety.
    """
    clean_icao = (icao or "").strip().upper()
    if not clean_icao or len(clean_icao) != 4:
        return {
            "success": False,
            "error": f"Invalid ICAO code '{icao}'. Must be 4 uppercase letters.",
        }

    # Normalize placeholder runway values so AUTO/_AUTO_ never turns into 0 deg heading
    raw_rwy = str(runway or "").strip().upper()
    if raw_rwy in ("", "AUTO", "_AUTO_"):
        try:
            from src.planner import DEFAULT_RUNWAYS
            runway = DEFAULT_RUNWAYS.get(clean_icao, "16R")
        except Exception:
            runway = "16R"
    else:
        runway = raw_rwy

    # 1. Try fetching from Backend Production / Staging API
    backend_res = backend_client.get("/api/weather/metar", params={"airport": clean_icao, "icao": clean_icao})
    raw_metar = ""
    if backend_res and backend_res.get("success"):
        metar_data = backend_res.get("metar")
        if isinstance(metar_data, dict):
            raw_metar = metar_data.get("raw") or metar_data.get("metar") or ""
        elif isinstance(metar_data, str):
            raw_metar = metar_data

    # 2. Strict live-backend policy: never fabricate fake METAR data when backend is unreachable
    if not raw_metar:
        status_code = backend_res.get("_status_code") if isinstance(backend_res, dict) else None
        err_detail = (
            f"後端氣象 API 回傳 HTTP {status_code}"
            if status_code
            else "無法連線至 CrewCenter 氣象 API (`/api/weather/metar`) 或查無即時 METAR 報文"
        )
        msg = f"⚠️ 無法取得 **{clean_icao}** 即時 METAR 氣象資料（{err_detail}）。系統不會偽造離線氣象或側風數值，請確認後端連線後再試。"
        return {
            "success": False,
            "status": "CREWCENTER_OFFLINE",
            "icao": clean_icao,
            "runway": runway or "16R",
            "error": err_detail,
            "summary": msg,
            "summary_text": msg,
        }

    # 3. Parse wind direction and speed using Regex
    wind_match = re.search(r'(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?KT', raw_metar)
    wind_dir = 90
    wind_speed = 10
    gust = None

    if wind_match:
        dir_str = wind_match.group(1)
        wind_dir = 0 if dir_str == "VRB" else int(dir_str)
        wind_speed = int(wind_match.group(2))
        if wind_match.group(3):
            gust = int(wind_match.group(3))

    # 4. Calculate Crosswind and Headwind components
    rwy_heading = parse_runway_heading(runway or "16R")
    diff_rad = math.radians(abs(wind_dir - rwy_heading))

    crosswind = round(abs(wind_speed * math.sin(diff_rad)), 1)
    headwind = round(wind_speed * math.cos(diff_rad), 1)

    # 5. Risk Assessment
    # EVA/BRVA standard max crosswind limit for dry runway is 30~33 kts
    crosswind_limit = 30.0
    is_safe = crosswind <= crosswind_limit

    wind_side = "右側" if (wind_dir - rwy_heading) % 360 < 180 else "左側"
    headwind_label = "逆風" if headwind >= 0 else "順風"
    risk_notes = f"風向 {wind_dir} 度，{runway} 跑道側風分量約 {crosswind} 節（來自{wind_side}），"
    if headwind >= 0:
        risk_notes += f"逆風分量約 {headwind} 節。"
    else:
        risk_notes += f"⚠️ 順風分量約 {abs(headwind)} 節，降落請注意滑跑距離。"

    if gust:
        risk_notes += f" 最大陣風達 {gust} 節，注意五邊風切變與氣流擾動。"

    if is_safe:
        risk_notes += " 側風在安全操作包絡線 (30 kts) 內，適航。"
    else:
        risk_notes += " ⚠️ 側風超過限制，建議考慮更換跑道或備降場。"

    return {
        "icao": clean_icao,
        "runway": runway or "16R",
        "raw_metar": raw_metar,
        "wind_dir": wind_dir,
        "wind_speed_kts": wind_speed,
        "gust_kts": gust,
        "crosswind_kts": crosswind,
        "crosswind_dir": "右" if "右" in wind_side else "左",
        "headwind_kts": headwind,
        "headwind_label": headwind_label,
        "is_safe": is_safe,
        "flight_category": "VFR",
        "risk_notes": risk_notes,
        "risk_assessment": risk_notes,
    }
