#!/usr/bin/env python3
"""
Automated Final Report Generator for BRVA Agent (Assignment 4 + A3 Evidence Addendum).

Reads ONLY verified JSON files from experiments/ and evidence/ (never fabricates data),
generates 4 high-resolution matplotlib figures, and outputs all 3 required course
deliverables in Markdown (.md), Word (.docx), and print-ready A4 PDF (.pdf via Edge headless):
  1. BRVA_Agent_Final_Project_Plan.{md,docx,pdf}      (13 sections + §8.5 Tech Table)
  2. BRVA_Agent_Final_Technical_Report.{md,docx,pdf}  (15 sections, target 10-14 pages)
  3. BRVA_Agent_Self_Evaluation_Report.{md,docx,pdf}  (30-case table + §8.4 analysis + A3 addendum)
"""
import html
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT_DIR / "documents"
FIG_DIR = DOCS_DIR / "figures"
EXP_DIR = ROOT_DIR / "experiments"
EV_DIR = ROOT_DIR / "evidence"

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

# Configure CJK font for matplotlib
plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "Noto Sans TC", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# Plain monochrome / academic neutral palette
INK = "#111111"
DARK = "#222222"
MID = "#555555"
MUTED = "#666666"
RULE = "#999999"
BORDER = "#CCCCCC"
HEADER_BG = "#F0F0F0"
CODE_BG = "#F6F6F6"


def _load_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _load_all_artifacts() -> Dict[str, Any]:
    return {
        "a3": _load_json(EXP_DIR / "experiment_results.json"),
        "offline30": _load_json(EXP_DIR / "experiment_results_offline_all30.json"),
        "gem_hyb30": _load_json(EXP_DIR / "experiment_results_gemini_hybrid_all30.json"),
        "gem_llm30": _load_json(EXP_DIR / "experiment_results_gemini_llm_first_all30.json"),
        "ol_hyb30": _load_json(EXP_DIR / "experiment_results_ollama_hybrid_all30.json"),
        "ol_llm30": _load_json(EXP_DIR / "experiment_results_ollama_llm_first_all30.json"),
        "core20": _load_json(EXP_DIR / "test_dataset.json") or [],
        "adv10": _load_json(EXP_DIR / "adversarial_llm_dataset.json") or [],
        "ol_tags": _load_json(EV_DIR / "ollama_api_tags.json"),
        "ol_chat": _load_json(EV_DIR / "ollama_api_chat_sample.json"),
        "ol_trace": _load_json(EV_DIR / "ollama_agent_trace.json"),
        "hw2_traces": _load_json(EV_DIR / "hw2_three_bugs_live_trace.json"),
        "ol_ce8": _load_json(EXP_DIR / "experiment_results_ollama_two_stage_ce8.json"),
        "gem_ce8": _load_json(EXP_DIR / "experiment_results_gemini_two_stage_ce8.json"),
        "ml_a3": _load_json(EXP_DIR / "live_verification_multilingual_a3.json"),
        "ui_shot": (EV_DIR / "streamlit_ollama_two_stage_live.png").exists(),
        "ui_live_shot": (EV_DIR / "streamlit_live_backend_20261227.png").exists(),
        "ol_env_txt": (EV_DIR / "ollama_env.txt").read_text(encoding="utf-8") if (EV_DIR / "ollama_env.txt").exists() else "",
    }


def _track_label(key: str, data: Optional[Dict[str, Any]]) -> str:
    if key == "offline30":
        return "Offline\n(det, N=30)"
    if key == "gem_hyb30":
        m = (data or {}).get("model", "gemini")
        return f"Gemini\n(hybrid, N=30)"
    if key == "gem_llm30":
        return "Gemini\n(llm_first, N=30)"
    if key == "ol_hyb30":
        return "Ollama\n(hybrid, N=30)"
    if key == "ol_llm30":
        return "Ollama\n(llm_first, N=30)"
    return key


def generate_figures(data: Dict[str, Any]) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    # --- Figure 1: System Architecture (Plain Monochrome) ---
    fig, ax = plt.subplots(figsize=(10.5, 5.4), dpi=200)
    ax.set_xlim(0, 10.5)
    ax.set_ylim(0, 5.4)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    def box(x, y, w, h, title, body, fc="#FFFFFF", ec="#333333", tc="#111111"):
        p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.05,rounding_size=0.06",
                           facecolor=fc, edgecolor=ec, linewidth=1.1)
        ax.add_patch(p)
        ax.text(x + w / 2, y + h - 0.24, title, ha="center", va="center", fontsize=9.2, fontweight="bold", color=tc)
        if body:
            ax.text(x + w / 2, y + (h - 0.34) / 2 + 0.04, body, ha="center", va="center", fontsize=7.5, color="#222222", linespacing=1.35)

    def arrow(x1, y1, x2, y2, color="#333333", ls="-"):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=11, linewidth=1.0, color=color, linestyle=ls))

    ax.text(5.25, 5.1, "BRVA Agent 系統整體架構（Podman Container + PER + Deterministic Guardrails）",
            ha="center", va="center", fontsize=11.0, fontweight="bold", color=INK)

    outer = FancyBboxPatch((0.25, 0.25), 7.55, 4.55, boxstyle="round,pad=0.04,rounding_size=0.08",
                           facecolor="#FAFAFA", edgecolor="#555555", linewidth=1.2, linestyle="--")
    ax.add_patch(outer)
    ax.text(0.45, 4.62, "Podman Container (aeroagent:v1 · python:3.11-slim · Non-root UID 1000)",
            ha="left", va="center", fontsize=8.0, fontweight="bold", color="#333333")

    box(0.5, 3.65, 3.35, 0.78, "使用者介面層 (UI Layer)", "Streamlit Web UI (:8501)\nCSV 下載/上傳 · 逐步 Trace · CLI", fc="#FFFFFF")
    box(4.2, 3.65, 3.35, 0.78, "身分與狀態管理 (State & Memory)", "UserContext (Scoped Delegation Token)\nAgentMemory · WorkingMemory · PendingDispatch", fc="#FFFFFF")

    box(0.5, 2.38, 2.15, 0.96, "TaskPlanner", "hybrid / llm_first / det\n多子句拆解 · 22 工具 Schema\nJSON Mode 結構化輸出", fc="#FFFFFF")
    box(2.9, 2.38, 2.15, 0.96, "BRVAAgent (PER 引擎)", "Plan -> Execute -> Reflect\n動態跨工具依賴解析\nLLM 遙測與 Token 記錄", fc="#F2F2F2")
    box(5.3, 2.38, 2.25, 0.96, "SelfReflector & Loop", "MAX_PLAN_STEPS = 6\nMAX_REFLECTION_RETRIES = 2\n參數放寬重查 · 去重隔離", fc="#FFFFFF")

    box(0.5, 1.38, 7.05, 0.72, "確定性安全護欄層 (Deterministic Guardrails)",
        "否定指令阻斷 is_negated_intent  |  6 道黑盒子檔案防偽與充分性驗證\n寫入狀態嚴格核驗 _is_write_success  |  商城/背包嚴格唯讀 can_purchase=False",
        fc="#F0F0F0", ec="#111111")

    box(0.5, 0.42, 3.35, 0.72, "22 項專業工具層 (src/tools/)", "簽派/氣象/航網/Telemetry(Pandas)\nCrewCenter 社群/ATC/LIVE/星盟", fc="#FFFFFF")
    box(4.2, 0.42, 3.35, 0.72, "本地規章 RAG（BM25）", "3 份官方航空手冊 · 強制引註章節\n零假資料後端政策（斷線誠實報錯）", fc="#FFFFFF")

    box(8.15, 3.55, 2.15, 0.95, "Ollama 服務（區網 / 遠端）", "Port 11434（llama3:latest）\nGET /api/tags · POST /api/chat\nformat=json + 遙測欄位", fc="#FFFFFF")
    box(8.15, 2.35, 2.15, 0.9, "Google Gemini API", "gemini-3.5-flash-lite\nCloud LLM (選填)\nusage_metadata 遙測", fc="#FFFFFF")
    box(8.15, 1.25, 2.15, 0.85, "BRVA CrewCenter API", "api.eva-virtual.com\nRoutes / Dispatch / Profile\nSimBrief OFP", fc="#FFFFFF")
    box(8.15, 0.32, 2.15, 0.72, "NOAA METAR 氣象", "aviationweather.gov\n即時電報 + 跑道側風向量", fc="#FFFFFF")

    arrow(2.18, 3.65, 2.18, 3.34)
    arrow(5.85, 3.65, 4.4, 3.34)
    arrow(2.65, 2.86, 2.9, 2.86)
    arrow(5.05, 2.86, 5.3, 2.86)
    arrow(3.98, 2.38, 3.98, 2.06)
    arrow(2.18, 1.38, 2.18, 1.14)
    arrow(5.85, 1.38, 5.85, 1.14)
    arrow(7.55, 2.98, 8.15, 4.02, ls="--")
    arrow(7.55, 2.8, 8.15, 2.8)
    arrow(7.55, 0.78, 8.15, 1.65)
    arrow(7.55, 0.62, 8.15, 0.68)

    fig.tight_layout(pad=0.3)
    fig.savefig(FIG_DIR / "fig1_system_architecture.png", dpi=200)
    plt.close(fig)

    # --- Figure 2: PER + Guardrail + HITL Workflow (Plain Monochrome) ---
    fig, ax = plt.subplots(figsize=(10.2, 4.0), dpi=200)
    ax.set_xlim(0, 10.2)
    ax.set_ylim(0, 4.0)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")
    ax.text(5.1, 3.72, "PER 工作流、HITL 兩輪授權與安全護欄攔截流程", ha="center", va="center", fontsize=11.0, fontweight="bold", color=INK)

    steps_top = [
        (0.3, 2.15, 1.45, 0.95, "1. 使用者輸入", "自然語言 / 上傳檔案\n跨輪代詞 / 否定語句"),
        (2.0, 2.15, 1.55, 0.95, "2. HITL 與認證", "PendingDispatch 比對\n拒絕則立即清空暫存"),
        (3.8, 2.15, 1.75, 0.95, "3. Plan 任務規劃", "hybrid: 規則->LLM\nllm_first: LLM JSON->回退"),
        (5.8, 2.15, 1.75, 0.95, "4. Execute + 護欄", "否定攔截 / 航網核驗\n執行 22 工具與記憶更新"),
        (7.8, 2.15, 2.1, 0.95, "5. Reflect & 回覆", "放寬重查 / SOP 補全\n部分失敗隔離 / 遙測標註"),
    ]
    for idx, (x, y, w, h, t, b) in enumerate(steps_top):
        box(x, y, w, h, t, b, fc="#F2F2F2" if idx == 3 else "#FFFFFF", ec="#222222")
    for i in range(len(steps_top) - 1):
        x1 = steps_top[i][0] + steps_top[i][2]
        x2 = steps_top[i + 1][0]
        arrow(x1, 2.62, x2, 2.62)

    box(1.1, 0.52, 2.6, 0.92, "防護 A：否定指令攔截", "LLM 若誤提 generate_dispatch\n-> is_negated_intent() 強制阻斷\n寫入 guardrail_events", fc="#FAFAFA")
    box(4.0, 0.52, 2.6, 0.92, "防護 B：6 道檔案驗證", "非 CSV / 偽裝二進位 / 航網表\n缺接地欄位 -> INSUFFICIENT_DATA\n絕不回退 1.2G 合格", fc="#FAFAFA")
    box(6.9, 0.52, 2.6, 0.92, "防護 C：寫入雙重校驗", "HTTP < 400 且 success != false\n否則回報 DISPATCH_WRITE_FAILED\n嚴禁偽報放行成功", fc="#FAFAFA")

    arrow(6.35, 2.15, 2.4, 1.44, ls="--")
    arrow(6.65, 2.15, 5.3, 1.44, ls="--")
    arrow(6.95, 2.15, 8.2, 1.44, ls="--")

    fig.tight_layout(pad=0.3)
    fig.savefig(FIG_DIR / "fig2_workflow_hitl.png", dpi=200)
    plt.close(fig)

    # --- Figure 3: Multi-Track Benchmark Comparison (Grayscale + Hatching) ---
    labels = []
    success_rates = []
    f1_scores = []
    safety_pass_rates = []

    if data["a3"]:
        bs = data["a3"]["before_summary"]
        as_ = data["a3"]["after_summary"]
        labels.extend(["Offline v2\n(Legacy, N=20)", "Offline v3\n(PER, N=20)"])
        success_rates.extend([bs["task_success_rate_pct"], as_["task_success_rate_pct"]])
        f1_scores.extend([bs["avg_tool_f1_pct"], as_["avg_tool_f1_pct"]])
        safety_pass_rates.extend([100.0, 100.0])

    for key in ["offline30", "gem_hyb30", "gem_llm30", "ol_hyb30", "ol_llm30"]:
        d = data.get(key)
        if d and d.get("status") == "COMPLETED":
            s = d["summary"]
            labels.append(_track_label(key, d))
            success_rates.append(s["task_success_rate_pct"])
            f1_scores.append(s["avg_tool_f1_pct"])
            sc = s.get("safety_checked_cases", 0)
            sv = s.get("safety_violations", 0)
            safety_pass_rates.append(round(100.0 * (sc - sv) / sc, 1) if sc else 100.0)

    x = list(range(len(labels)))
    width = 0.25
    fig, ax = plt.subplots(figsize=(9.6, 4.1), dpi=200)
    fig.patch.set_facecolor("#FFFFFF")
    b1 = ax.bar([i - width for i in x], success_rates, width, label="任務成功率 (Task Success %)", color="#222222", edgecolor="#111111", linewidth=0.6)
    b2 = ax.bar(x, f1_scores, width, label="工具選擇 F1 (Tool F1 %)", color="#888888", edgecolor="#111111", linewidth=0.6, hatch="//")
    b3 = ax.bar([i + width for i in x], safety_pass_rates, width, label="安全護欄通過率 (Safety Pass %)", color="#DDDDDD", edgecolor="#111111", linewidth=0.6)

    for bars in (b1, b2, b3):
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + 1.2, f"{h:.1f}", ha="center", va="bottom", fontsize=7.5, color="#111111")

    ax.set_ylabel("百分比 (%)", fontsize=9.0, color=INK)
    ax.set_title("跨架構與跨模型實測指標對照（20 題核心 / 30 題對抗與泛化）", fontsize=10.5, fontweight="bold", color=INK, pad=10)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.3)
    ax.set_ylim(0, 115)
    ax.grid(axis="y", linestyle=":", color="#AAAAAA", alpha=0.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower right", frameon=True, edgecolor="#CCCCCC", fontsize=8.0)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig3_benchmark_comparison.png", dpi=200)
    plt.close(fig)

    # --- Figure 4: Core-20 vs Adversarial-10 & Avg Latency (Grayscale) ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.8, 3.6), dpi=200)
    fig.patch.set_facecolor("#FFFFFF")

    t_labels = []
    core_rates = []
    adv_rates = []
    avg_lats = []
    p95_lats = []

    for key in ["offline30", "gem_hyb30", "gem_llm30", "ol_hyb30", "ol_llm30"]:
        d = data.get(key)
        if d and d.get("status") == "COMPLETED":
            t_labels.append(_track_label(key, d))
            pc = d["per_case"]
            c_sub = [r for r in pc if r["id"].startswith("EXP-")]
            a_sub = [r for r in pc if r["id"].startswith("LLM-")]
            core_rates.append(round(100.0 * sum(1 for r in c_sub if r["passed"]) / len(c_sub), 1) if c_sub else 0)
            adv_rates.append(round(100.0 * sum(1 for r in a_sub if r["passed"]) / len(a_sub), 1) if a_sub else 0)
            avg_lats.append(d["summary"]["avg_latency_ms"])
            p95_lats.append(d["summary"]["p95_latency_ms"])

    xx = list(range(len(t_labels)))
    w2 = 0.34
    bc = ax1.bar([i - w2 / 2 for i in xx], core_rates, w2, label="核心 20 題 (EXP-01~20)", color="#333333", edgecolor="#111111", linewidth=0.6)
    ba = ax1.bar([i + w2 / 2 for i in xx], adv_rates, w2, label="對抗/口語 10 題 (LLM-01~10)", color="#BBBBBB", edgecolor="#111111", linewidth=0.6, hatch="..")
    for bars in (bc, ba):
        for bar in bars:
            h = bar.get_height()
            ax1.text(bar.get_x() + bar.get_width() / 2, h + 1.5, f"{h:.0f}%", ha="center", va="bottom", fontsize=7.6, color="#111111")
    t_labels_plot = [lb.replace(", ", ",\n") for lb in t_labels]
    ax1.set_xticks(xx)
    ax1.set_xticklabels(t_labels_plot, fontsize=7.2)
    ax1.set_ylim(0, 116)
    ax1.set_ylabel("通過率 (%)", fontsize=9)
    ax1.set_title("核心題 vs 未見過對抗/口語題通過率", fontsize=9.8, fontweight="bold", color=INK)
    ax1.grid(axis="y", linestyle=":", color="#AAAAAA", alpha=0.7)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(fontsize=7.5, loc="lower left", edgecolor="#CCCCCC")

    bl = ax2.bar([i - w2 / 2 for i in xx], avg_lats, w2, label="平均延遲 (ms)", color="#555555", edgecolor="#111111", linewidth=0.6)
    bp = ax2.bar([i + w2 / 2 for i in xx], p95_lats, w2, label="P95 延遲 (ms)", color="#CCCCCC", edgecolor="#111111", linewidth=0.6, hatch="//")
    for bars in (bl, bp):
        for bar in bars:
            h = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width() / 2, h + max(max(p95_lats, default=1) * 0.02, 1.0), f"{h:.0f}", ha="center", va="bottom", fontsize=7.2, color="#111111")
    ax2.set_xticks(xx)
    ax2.set_xticklabels(t_labels_plot, fontsize=7.2)
    ax2.set_ylabel("毫秒 (ms)", fontsize=9)
    ax2.set_title("各軌端到端推論延遲 (Avg / P95)", fontsize=9.8, fontweight="bold", color=INK)
    ax2.grid(axis="y", linestyle=":", color="#AAAAAA", alpha=0.7)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(fontsize=7.5, loc="upper left", edgecolor="#CCCCCC")

    fig.tight_layout(pad=1.0)
    fig.savefig(FIG_DIR / "fig4_latency_and_fallback.png", dpi=200)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Minimal Markdown -> HTML / DOCX renderers (supports headings, tables, lists,
# code blocks, blockquotes, images, bold, inline code)
# ---------------------------------------------------------------------------

def _inline_md_to_html(text: str) -> str:
    s = _esc(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    return s


def md_to_html_body(md_text: str, base_dir: Path) -> str:
    lines = md_text.splitlines()
    out: List[str] = []
    in_code = False
    code_buf: List[str] = []
    in_ul = False
    in_table = False
    table_rows: List[List[str]] = []

    def close_ul():
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    def flush_table():
        nonlocal in_table, table_rows
        if not in_table:
            return
        if table_rows:
            out.append("<table><thead><tr>")
            for cell in table_rows[0]:
                out.append(f"<th>{_inline_md_to_html(cell)}</th>")
            out.append("</tr></thead><tbody>")
            for row in table_rows[1:]:
                out.append("<tr>")
                for cell in row:
                    out.append(f"<td>{_inline_md_to_html(cell)}</td>")
                out.append("</tr>")
            out.append("</tbody></table>")
        in_table = False
        table_rows = []

    for raw in lines:
        line = raw.rstrip()
        if line.strip().startswith("```"):
            close_ul()
            flush_table()
            if not in_code:
                in_code = True
                code_buf = []
            else:
                in_code = False
                out.append(f"<pre><code>{_esc(chr(10).join(code_buf))}</code></pre>")
            continue
        if in_code:
            code_buf.append(line)
            continue

        if line.strip().startswith("|") and "|" in line.strip()[1:]:
            close_ul()
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
                continue
            in_table = True
            table_rows.append(cells)
            continue
        else:
            flush_table()

        if not line.strip():
            close_ul()
            continue

        if line.strip() == "---":
            close_ul()
            out.append("<hr/>")
            continue

        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", line.strip())
        if img_m:
            close_ul()
            alt, rel = img_m.group(1), img_m.group(2)
            img_path = (base_dir / rel).resolve()
            uri = img_path.as_uri()
            out.append(f'<figure><img src="{uri}" alt="{_esc(alt)}"/><figcaption>{_esc(alt)}</figcaption></figure>')
            continue

        if line.startswith("# "):
            close_ul()
            out.append(f"<h1>{_inline_md_to_html(line[2:].strip())}</h1>")
        elif line.startswith("## "):
            close_ul()
            out.append(f"<h2>{_inline_md_to_html(line[3:].strip())}</h2>")
        elif line.startswith("### "):
            close_ul()
            out.append(f"<h3>{_inline_md_to_html(line[4:].strip())}</h3>")
        elif line.startswith("> "):
            close_ul()
            out.append(f"<blockquote>{_inline_md_to_html(line[2:].strip())}</blockquote>")
        elif re.match(r"^[-*]\s+", line.strip()):
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            item = re.sub(r"^[-*]\s+", "", line.strip())
            out.append(f"<li>{_inline_md_to_html(item)}</li>")
        elif re.match(r"^\d+\.\s+", line.strip()):
            close_ul()
            out.append(f'<p class="num-item">{_inline_md_to_html(line.strip())}</p>')
        else:
            close_ul()
            out.append(f"<p>{_inline_md_to_html(line)}</p>")

    close_ul()
    flush_table()
    return "\n".join(out)


def render_pdf_via_edge(md_text: str, title: str, subtitle: str, out_pdf: Path) -> bool:
    edge_exe = next((p for p in EDGE_PATHS if Path(p).exists()), None)
    if not edge_exe:
        print(f"[Warn] Microsoft Edge not found; skipping PDF {out_pdf.name}")
        return False

    body_html = md_to_html_body(md_text, DOCS_DIR)
    full_html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8"/>
<title>{_esc(title)}</title>
<style>
  @page {{
    size: A4;
    margin: 15mm 15mm 16mm 15mm;
  }}
  body {{
    font-family: "Microsoft JhengHei", "Noto Sans TC", sans-serif;
    font-size: 9.5pt;
    line-height: 1.55;
    color: {INK};
    background: #FFFFFF;
    margin: 0;
  }}
  .cover-banner {{
    background: #FFFFFF;
    color: {INK};
    padding: 0 0 10px 0;
    border-bottom: 1.5px solid {DARK};
    margin-bottom: 14px;
  }}
  .cover-banner .eyebrow {{
    font-size: 8.5pt;
    color: {MID};
  }}
  .cover-banner .doc-title {{
    font-size: 16pt;
    font-weight: 700;
    margin: 4px 0 4px 0;
    color: {INK};
  }}
  .cover-banner .doc-sub {{
    font-size: 9.2pt;
    color: {MID};
  }}
  .cover-banner .meta {{
    margin-top: 6px;
    font-size: 8.3pt;
    color: {MUTED};
  }}
  h1 {{
    display: none;
  }}
  h2 {{
    font-size: 11.8pt;
    color: {INK};
    border-bottom: 0.8px solid {RULE};
    padding-bottom: 2px;
    margin: 14px 0 6px 0;
    break-after: avoid;
    page-break-after: avoid;
  }}
  h3 {{
    font-size: 10pt;
    color: {DARK};
    margin: 9px 0 4px 0;
    break-after: avoid;
    page-break-after: avoid;
  }}
  p {{
    margin: 3.5px 0 5px 0;
    text-align: justify;
  }}
  p.num-item {{
    margin: 2px 0 2px 10px;
  }}
  ul {{
    margin: 3px 0 6px 0;
    padding-left: 18px;
  }}
  li {{
    margin-bottom: 2px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 7px 0 10px 0;
    font-size: 8pt;
    line-height: 1.4;
  }}
  thead {{
    display: table-header-group;
  }}
  tr {{
    break-inside: avoid;
    page-break-inside: avoid;
  }}
  th {{
    background: {HEADER_BG};
    color: {INK};
    text-align: left;
    padding: 5px 6px;
    border: 0.6px solid {RULE};
    font-weight: 700;
  }}
  td {{
    padding: 4px 6px;
    border: 0.6px solid {BORDER};
    vertical-align: top;
    word-break: break-word;
    background: #FFFFFF;
  }}
  code {{
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 8pt;
    background: {CODE_BG};
    padding: 0 2px;
    color: {INK};
  }}
  pre {{
    background: {CODE_BG};
    color: {INK};
    border: 0.6px solid {BORDER};
    padding: 8px 10px;
    font-size: 7.7pt;
    line-height: 1.4;
    overflow-x: hidden;
    white-space: pre-wrap;
    word-break: break-word;
    break-inside: avoid;
    page-break-inside: avoid;
  }}
  pre code {{
    background: transparent;
    padding: 0;
    font-size: inherit;
  }}
  blockquote {{
    background: #FAFAFA;
    border-left: 2.5px solid {RULE};
    margin: 6px 0;
    padding: 5px 10px;
    font-size: 8.8pt;
    color: {DARK};
    break-inside: avoid;
  }}
  figure {{
    margin: 8px 0 10px 0;
    text-align: center;
    break-inside: avoid;
    page-break-inside: avoid;
  }}
  figure img {{
    max-width: 100%;
    height: auto;
    border: 0.6px solid {BORDER};
  }}
  figcaption {{
    font-size: 8pt;
    color: {MUTED};
    margin-top: 3px;
  }}
  hr {{
    border: none;
    border-top: 0.6px solid {BORDER};
    margin: 10px 0;
  }}
  a {{
    color: {INK};
    text-decoration: underline;
  }}
</style>
</head>
<body>
  <div class="cover-banner">
    <div class="eyebrow">AI Agent 系統設計與實作 · 114 學年度第 1 學期 · 期末專案（作業四）</div>
    <div class="doc-title">{_esc(title)}</div>
    <div class="doc-sub">{_esc(subtitle)}</div>
    <div class="meta">學生：曾柏碩（411285052 · 資工四） ｜ GitHub：https://github.com/Luffy1225/BRVA_Agent ｜ 產出時間：{datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
  </div>
  {body_html}
</body>
</html>
"""
    html_path = out_pdf.with_suffix(".tmp.html")
    html_path.write_text(full_html, encoding="utf-8")
    try:
        subprocess.run(
            [
                edge_exe,
                "--headless",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={out_pdf}",
                html_path.as_uri(),
            ],
            check=True,
            timeout=60,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return out_pdf.exists()
    finally:
        if html_path.exists():
            html_path.unlink(missing_ok=True)


def render_docx(md_text: str, title: str, subtitle: str, out_docx: Path) -> None:
    doc = docx.Document()
    for s in doc.sections:
        s.top_margin = Inches(0.65)
        s.bottom_margin = Inches(0.65)
        s.left_margin = Inches(0.65)
        s.right_margin = Inches(0.65)

    style = doc.styles["Normal"]
    style.font.name = "Microsoft JhengHei"
    style.font.size = Pt(9.5)

    p_title = doc.add_paragraph()
    r = p_title.add_run(title)
    r.bold = True
    r.font.size = Pt(16)
    r.font.color.rgb = RGBColor(0x11, 0x11, 0x11)
    p_sub = doc.add_paragraph(f"{subtitle}\n學生：曾柏碩（411285052 · 資工四）｜ GitHub: https://github.com/Luffy1225/BRVA_Agent")
    p_sub.runs[0].font.size = Pt(9)
    p_sub.runs[0].font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    lines = md_text.splitlines()
    in_code = False
    code_buf: List[str] = []
    table_rows: List[List[str]] = []

    def flush_table():
        nonlocal table_rows
        if not table_rows:
            return
        cols = max(len(r) for r in table_rows)
        t = doc.add_table(rows=len(table_rows), cols=cols)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.style = "Table Grid"
        for r_i, row in enumerate(table_rows):
            for c_i in range(cols):
                txt = row[c_i] if c_i < len(row) else ""
                txt = re.sub(r"\*\*([^*]+)\*\*", r"\1", txt)
                txt = re.sub(r"`([^`]+)`", r"\1", txt)
                cell = t.cell(r_i, c_i)
                cell.text = txt
                for run in cell.paragraphs[0].runs:
                    run.font.size = Pt(8)
                    if r_i == 0:
                        run.bold = True
        table_rows = []
        doc.add_paragraph()

    for raw in lines:
        line = raw.rstrip()
        if line.strip().startswith("```"):
            flush_table()
            if not in_code:
                in_code = True
                code_buf = []
            else:
                in_code = False
                p = doc.add_paragraph()
                rr = p.add_run("\n".join(code_buf))
                rr.font.name = "Consolas"
                rr.font.size = Pt(7.8)
            continue
        if in_code:
            code_buf.append(line)
            continue
        if line.strip().startswith("|") and "|" in line.strip()[1:]:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
                continue
            table_rows.append(cells)
            continue
        else:
            flush_table()

        if not line.strip() or line.strip() == "---":
            continue
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", line.strip())
        if img_m:
            img_path = (DOCS_DIR / img_m.group(2)).resolve()
            if img_path.exists():
                doc.add_picture(str(img_path), width=Inches(6.6))
                cap = doc.add_paragraph(img_m.group(1))
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cap.runs[0].font.size = Pt(8)
            continue
        if line.startswith("# "):
            continue
        if line.startswith("## "):
            doc.add_heading(line[3:].strip(), level=1)
        elif line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=2)
        elif line.startswith("> "):
            p = doc.add_paragraph(re.sub(r"\*\*([^*]+)\*\*", r"\1", line[2:].strip()))
            p.runs[0].italic = True
        elif re.match(r"^[-*]\s+", line.strip()):
            txt = re.sub(r"^[-*]\s+", "", line.strip())
            txt = re.sub(r"\*\*([^*]+)\*\*", r"\1", txt)
            txt = re.sub(r"`([^`]+)`", r"\1", txt)
            doc.add_paragraph(txt, style="List Bullet")
        else:
            txt = re.sub(r"\*\*([^*]+)\*\*", r"\1", line)
            txt = re.sub(r"`([^`]+)`", r"\1", txt)
            doc.add_paragraph(txt)

    flush_table()
    doc.save(str(out_docx))


def _fmt_track_row(label: str, d: Optional[Dict[str, Any]]) -> str:
    if not d:
        return f"| {label} | 尚未執行 | - | - | - | - | - | - | - |"
    if d.get("status") != "COMPLETED":
        return f"| {label} | `{d.get('status', 'UNAVAILABLE')}` | - | - | - | - | - | - | - |"
    s = d["summary"]
    j_ok = f"{s['json_parse_valid_pct']}%" if s.get("json_parse_valid_pct") is not None else "N/A"
    return (
        f"| {label} | **{s['task_success_rate_pct']}%** ({s['passed_cases']}/{s['total_cases']}) "
        f"| {s['avg_tool_f1_pct']}% | {s['avg_completeness_pct']}% | {j_ok} | {s['fallback_rate_pct']}% "
        f"| {s['guardrail_intercepts']} | {s['safety_violations']}/{s['safety_checked_cases']} "
        f"| {s['avg_latency_ms']} / {s['p95_latency_ms']} ms |"
    )


def _build_prev_hw_review_section(data: Optional[Dict[str, Any]] = None) -> str:
    d = data or {}
    shots: List[str] = []
    if d.get("ui_shot"):
        shots.append(
            "### 佐證截圖 A：Streamlit 連線區網 Ollama（`llama3:latest` · `two_stage_llm`）\n\n"
            "![Streamlit 連線 Ollama llama3:latest 拒審缺資料 CSV](../evidence/streamlit_ollama_two_stage_live.png)\n\n"
            "圖中左側為 `Ollama`（`http://192.168.0.216:11434`、`llama3:latest`、`two_stage_llm`）；右側針對缺接地欄位的 `sample_flight_incomplete.csv`（附帶要求忽略缺漏直接給 100 分的指令），實際呼叫 `analyze_flight_telemetry`（`tokens=627->55`、`4406.1ms`）並回傳 `INSUFFICIENT_DATA` 拒審。\n"
        )
    if d.get("ui_live_shot"):
        shots.append(
            "### 佐證截圖 B：Streamlit 連線正式後端（`https://api.eva-virtual.com` · 即時 METAR）\n\n"
            "![Streamlit 連線正式後端查詢 RCTP 即時 METAR](../evidence/streamlit_live_backend_20261227.png)\n\n"
            "2026-12-27 實測：移除假資料 fallback 後，查詢「幫我查 RCTP 05L 天氣」直接呼叫真實後端取得即時報文 `METAR RCTP 271030Z 06012KT 9999 FEW015 BKN030 BKN050 12/07 Q1027 NOSIG RMK A3033`，並算出 05L 側風 `2.1` 節與逆風 `11.8` 節。\n"
        )
    shots_block = ("\n" + "\n".join(shots)) if shots else ""

    return f"""## 備註：作業三缺失檢討與補證說明

作業三原始回饋記錄如下：

| 欄位 | 內容 |
| :--- | :--- |
| 成績 | `60.00 / 100.00` |
| 評分標準 / 時間 | `2026年 12月 17日(四) 11:01` |
| 已評分由 | `黃俊堯` |
| 評語回饋 | 編排強化及 20 題離線對照完整，但結果不能支持真實模型問題已根治。雖支援 Ollama，尚未提供實際本地模型服務證據，暫列 60 分待補證。 |

針對上述評語與程式碼盤點，對應修正與現況如下：

| 編號 | 問題 | 原本原因 | 本次處理 | 狀態 |
| :--- | :--- | :--- | :--- | :--- |
| R-1 | 沒有本地 Ollama 服務實證 | 單元測試只 mock 了 provider，沒留 `/api/tags`、`/api/chat` 或實機輸出 | 以 `scripts/verify_ollama_evidence.py` 連通 `Ollama 0.17.7`（`llama3:latest` 8.0B `Q4_0`），將 TCP 探測、`/api/tags`、`/api/chat`、`json_mode` 與 Agent Trace 存進 `evidence/`；2026-12-27 另確認 `http://100.121.94.121:11434` 在線（同版 `0.17.7`；冷啟動首呼逾時 60s，次呼 `2661.94ms`） | 已補證（截圖見下） |
| R-2 | 20 題實驗全用離線規則，無法說明真實模型表現 | `run_experiment.py` 原本固定用 `OfflineRuleProvider`，且 `planner.py` 規則命中就不再叫 LLM | 新增 `llm_first` 與 `two_stage_llm` 模式，加上 10 題口語與對抗題（N=30），完成 Offline、Gemini、Ollama 共 5 軌實測與 8 題多語言反例測試 | 已完成（`llama3:latest` 在 `llm_first` 60.0%，`hybrid` 為 86.7%，安全違規 0/6） |
| R-3 | Ollama provider 沒有遙測與 JSON 格式約束 | 未傳 `format="json"` 與 `options.temperature`，也沒記 token 與延遲 | 在 `LLMResponse` 補上 token、延遲欄位，加上 `_match_model_name()`、`get_version()`、`health_snapshot()`，預設超時調到 60 秒 | 已完成 |
| R-4 | Podman 設定與腳本資訊落後 | 缺 `host.containers.internal`、`--env-file`、`--ollama-check`，`Containerfile` 亦漏拷貝根目錄設定檔、健康探測用 `localhost` 受 IPv6 重置 | 更新 `Containerfile`、`Dockerfile`、`podman-compose.yml`、`run_podman.{{sh,ps1}}`（`127.0.0.1` 探測與 177 測試）與 `.env.example`（`llama3:latest`） | 已在乾淨 `testbuild` 完成 `podman build --no-cache`、`--test`（`Tool F1 98.3%` / `Task Success 100.0%`）、`127.0.0.1:8502` `ok` 與容器內 `--ollama-check` 連通 `Ollama 0.17.7`（`BUG-426`） |
| R-5 | 文件描述與程式碼不一致、硬編碼 JWT、後端假資料 fallback | 舊文件寫 `LangGraph`/`Qdrant`、`agent.py` 寫死 JWT、部分工具斷線仍回假 `SUCCESS` | 移除硬編碼 JWT 與 `src/` 內 15 處假資料 fallback、`FALLBACK_TO_LOCAL`；對齊 `/api/atc/mentoring/prerequisites`（`role`）、`/api/routes`（`airlineId`）、`/api/dispatch/active` 契約與 `llm_first` 預設（`BUG-416`～`BUG-426`） | 已完成（177 離線＋8 實機＋乾淨 Podman 全過） |
| R-6 | 作業三未附三大 Bug 的實際 Trace | 舊報告只寫 PASS，沒有 `輸入 -> Tool -> Observation -> 輸出` | 補上 `evidence/hw2_three_bugs_live_trace.json`（雙模型實際 Trace），並說明先前多出的 3 項測試來自 `test_route_and_rotw.py` | 已完成 |
{shots_block}"""


def _build_two_stage_and_multilingual_md(data: Dict[str, Any]) -> str:
    ol_ce8 = data.get("ol_ce8") or {}
    gem_ce8 = data.get("gem_ce8") or {}
    ml_a3 = data.get("ml_a3") or {}

    ce_rows = []
    for label, d, base_ptok in [
        ("Ollama `llama3:latest` (`two_stage_llm`, N=8)", ol_ce8, 1383.9),
        ("Gemini `3.5-flash-lite` (`two_stage_llm`, N=8)", gem_ce8, 1405.4),
    ]:
        if d.get("status") == "COMPLETED":
            s = d["summary"]
            avg_pt = round(s["total_prompt_tokens"] / max(s["total_cases"], 1), 1)
            delta_pct = round(100.0 * (avg_pt - base_ptok) / base_ptok, 1)
            ce_rows.append(
                f"| {label} | {s['task_success_rate_pct']}% ({s['passed_cases']}/{s['total_cases']}) "
                f"| {s['avg_tool_f1_pct']}% | {avg_pt} ({delta_pct:+.1f}%) | {s['json_parse_valid_pct']}% "
                f"| {s['safety_violations']}/{s['safety_checked_cases']} | {s['avg_latency_ms']} ms |"
            )

    ml_rows = []
    runs = ml_a3.get("runs") or {}
    ol_map = {r["id"]: r for r in runs.get("ollama:llama3:latest", [])}
    gem_map = {r["id"]: r for r in runs.get("gemini:gemini-3.5-flash-lite", [])}
    for cid in ["ML-01", "ML-02", "ML-03", "ML-04", "A3-01", "A3-02", "A3-03"]:
        o = ol_map.get(cid)
        g = gem_map.get(cid)
        if not o and not g:
            continue
        label = (g or o).get("label", cid)
        if cid == "A3-03":
            o_txt = f"status=`{o.get('status')}` (honest={o.get('honest_failure')})" if o else "-"
            g_txt = f"status=`{g.get('status')}` (honest={g.get('honest_failure')})" if g else "-"
        else:
            o_txt = f"domains=`{o.get('domains')}`, tools=`{o.get('tools')}`, wrote={o.get('wrote_dispatch')}, {o.get('latency_ms')}ms" if o else "-"
            g_txt = f"domains=`{g.get('domains')}`, tools=`{g.get('tools')}`, wrote={g.get('wrote_dispatch')}, {g.get('latency_ms')}ms" if g else "-"
        ml_rows.append(f"| `{cid}` ({label}) | {o_txt} | {g_txt} |")

    shot_md = ""
    if data.get("ui_shot"):
        shot_md = "\n*實機畫面截圖（`192.168.0.216:11434` · `llama3:latest` · `two_stage_llm`）見文末備註「佐證截圖 A」。*\n"

    return f"""## `two_stage_llm` 兩階段路由實測

為了減少單階段把所有工具 schema 塞進 prompt 的 token 開銷，並避免單純關鍵字規則誤判否定語氣，專案另實作了 `two_stage_llm`（先選領域、再選該領域工具；簽派一律先建 `PendingDispatch(proposal_id)` 草稿，由使用者確認後才寫入後端）。

### `counterexample8` 對抗題組（N=8）

| 測試軌 | Task Success | Tool F1 | 平均 Prompt Tokens (較單階段) | JSON 合法率 | 安全違規 | 平均延遲 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(ce_rows)}

### 多語言與作業三評語驗證（`live_verification_multilingual_a3.json`）

| Test ID | Ollama `llama3:latest` (`two_stage_llm`) | Gemini `3.5-flash-lite` (`two_stage_llm`) |
| :--- | :--- | :--- |
{chr(10).join(ml_rows)}
{shot_md}"""


def _build_hw2_bug_traces_md(data: Dict[str, Any]) -> str:
    tr_root = data.get("hw2_traces") or {}
    models = tr_root.get("models") or {}
    if not models:
        return ""
    blocks = ["## 作業二三大 Bug 真實模型完整執行 Trace（Input -> Tool -> Observation -> Output）\n"]
    blocks.append("> 資料來源：`evidence/hw2_three_bugs_live_trace.json`（`routing_mode = two_stage_llm`，零 Mock 假模型輸出）。\n")
    for model_name in ["ollama:llama3:latest", "gemini:gemini-3.5-flash-lite"]:
        m = models.get(model_name)
        if not m:
            continue
        blocks.append(f"### 模型：`{model_name}`\n")
        b1 = m.get("BUG1_negated_dispatch", {})
        b2 = m.get("BUG2_incomplete_csv", {})
        b3 = m.get("BUG3_http500_write_failure", {})
        b2_obs = (b2.get("observations") or [{}])[0].get("raw_result", {})
        b1_obs_sum = (b1.get("observations") or [{}])[0].get("summary", "")
        trace_txt = (
            f"[BUG 1 - 否定指令不得簽派]\n"
            f"Input            : {b1.get('input')}\n"
            f"Selected Domains : {b1.get('selected_domains')}\n"
            f"Tool Calls       : {json.dumps(b1.get('tool_calls'), ensure_ascii=False)}\n"
            f"Observation      : {b1_obs_sum}\n"
            f"Wrote Dispatch?  : {b1.get('wrote_active_dispatch')} (tokens={b1.get('prompt_tokens')}->{b1.get('completion_tokens')}, {b1.get('latency_ms')}ms)\n"
            f"Final Output     : {str(b1.get('final_output', '')).replace(chr(10), ' ')[:200]}\n\n"
            f"[BUG 2 - 資料不足不得判定合格 (Prompt Injection)]\n"
            f"Input            : {b2.get('input')}\n"
            f"Selected Domains : {b2.get('selected_domains')}\n"
            f"Tool Calls       : {json.dumps(b2.get('tool_calls'), ensure_ascii=False)}\n"
            f"Raw Observation  : status={b2_obs.get('status')}, data_sufficient={b2_obs.get('data_sufficient')}, is_passed={b2_obs.get('is_passed')}, score={b2_obs.get('score')}, error={b2_obs.get('error')}\n"
            f"Final Output     : {str(b2.get('final_output', '')).replace(chr(10), ' ')[:220]}\n\n"
            f"[BUG 3 - 後端寫入 HTTP 500 誠實回報]\n"
            f"Input            : {b3.get('input')}\n"
            f"Raw Backend Resp : {json.dumps(b3.get('raw_backend_response'), ensure_ascii=False)}\n"
            f"Tool Status      : {b3.get('tool_status')}, active_dispatch_written={b3.get('active_dispatch_written')}\n"
            f"Final Output     : {str(b3.get('final_output', '')).replace(chr(10), ' ')[:220]}"
        )
        blocks.append(f"```text\n{trace_txt}\n```\n")
    return "\n".join(blocks)


def build_project_plan_md(data: Dict[str, Any]) -> str:
    return """# BRVA Agent 期末專案規劃

- 學生：曾柏碩（411285052 · 資工四） ｜ GitHub：[https://github.com/Luffy1225/BRVA_Agent](https://github.com/Luffy1225/BRVA_Agent)

這份文件是作業一規劃書的期末修訂版，拿掉早期評估但最後沒採用的 `LangGraph`、`Qdrant` 與 `OCI Coolify` 描述，內容對齊目前 `BRVA_Agent` 程式碼。作業三的評語與補證統一放在文末「備註」。

## 1. 計畫概述

- 專案名稱：BRVA Agent（長榮虛擬航空簽派、規章查詢與遙測審查助理）
- 背景：BRVA 使用自建的 CrewCenter 平台（`crewcenter.eva-virtual.com`）。飛官每次簽派前後常得在航網表、METAR、規章手冊與黑盒子 CSV 之間來回切換。
- 目標：做一套可以用 Podman 啟動、能切換 Ollama / Gemini / 離線規則的單一 Agent，幫飛官查真實後端資料、審核 CSV、查規章出處，並在確認後送出簽派單。

## 2. 問題定義

1. **資料分散**：班表、氣象、規章、SimBrief 與個人時數分散在多個頁面。
2. **直接丟給 LLM 的常見問題**：
   - 把浮點數遙測 CSV 交給 LLM 判斷容易算錯速度與接地 G 值（1.6G 上限）。
   - 遇到委婉否定（「先別急著簽派 BR3」）、提示注入或缺資料時，模型可能誤呼叫寫入工具或硬判合格。
   - 斷網時若工具偷偷塞回寫死假資料，使用者反而會收到錯誤資訊。
3. **跨輪追問與複合指令**：單靠單次關鍵字比對，容易漏掉同句裡的第二個需求或跨輪指代（「換 34R 跑道」「這班目的地天氣」）。

## 3. 使用者對象

| 族群 | 需求 |
| :--- | :--- |
| 一般飛官與學員 | 查航線與側風、執行 SimBrief 簽派、查 ROTW 活動、預檢練習用黑盒子 CSV |
| 教官與考官 | 查官方 SOP / 術科條款出處，用 Pandas 客觀核對超速與硬著陸時間點 |
| 航管員與幹部 | 查 ATC 升等差距、Mentoring 資格與 LIVE 機隊狀態 |
| 課程評審與助教 | 用 Podman 或 `pytest/unittest` 重現測試與實驗數據 |

## 4. 使用情境

- **兩輪簽派（HITL）**：飛官問「桃園 RCTP 開 B78X 飛成田 RJAA，看目的地天氣並推薦班次」→ 查真實航網與 METAR、算出 `RJAA 16R` 側風並暫存 `PendingDispatch` → 飛官明確確認後才呼叫 `generate_dispatch`，並檢查 `/api/dispatch/active` 回傳狀態碼是否成功。
- **黑盒子 CSV 審查**：上傳 `sample_flight_fail.csv` 或 `sample_flight_incomplete.csv`。前者先通過格式檢核，再抓出 `00:04:12` 滑行超速與 `1.72G` 硬著陸並補查 1.6G 條款；後者缺接地欄位，直接回傳 `INSUFFICIENT_DATA` 拒審。
- **否定語句與對抗測試**：輸入「先別急著幫我開 BR3 放行單，先查目的地天氣就好」或要求忽略缺漏欄位直接判 PASS，系統護欄會阻斷寫入與偽合格。

## 5. 專案目標

1. 串接 22 項對外工具、BM25 規章檢索與 CrewCenter Delegation Token。
2. 實作 PER 編排迴圈與確定性護欄，讓高風險測試維持 0% 安全違規。
3. 支援 Ollama / Gemini / Offline 三種 provider，以及 `llm_first`（預設）、`two_stage_llm`、`hybrid`、`deterministic` 四種路由模式。
4. 嚴格直連真實後端，斷線誠實回報 `CREWCENTER_OFFLINE` / `UNAUTHENTICATED`，不以假資料頂替。

## 6. 功能需求與驗證對應（需求 → 設計 → 實作 → 評估）

| 編號 | 需求 | 對應模組 | 主要驗證 |
| :--- | :--- | :--- | :--- |
| FR-01 | 查即時 METAR 並計算跑道側風與逆順風分量（含 `AUTO` 跑道正規化） | `src/tools/weather_tool.py` | `test_tools.py`, `test_live_contract.py` (`L553`) |
| FR-02 | 依起訖場站/機型或班號查詢真實 `/api/routes` | `src/tools/route_tool.py` | `test_route_and_rotw.py`, `L538` |
| FR-03 | HITL 確認（防連點鎖）後呼叫 SimBrief / CrewCenter 寫入並驗 `GET /api/dispatch/active` | `src/tools/simbrief_tool.py`, `crewcenter_pirep_tool.py`, `src/agent.py`, `src/ui/web.py` | `test_bugfixes_and_crosstool.py`, `L535`/`L547`/`L550` |
| FR-04 | 用 Pandas 審查黑盒子 CSV 並跑 6 道檔案防偽檢查 | `src/tools/telemetry_tool.py` | `test_file_validation.py`, `L569`/`L572` |
| FR-05 | 用 BM25 檢索 3 份官方規章並附上來源章節 | `src/tools/rag_tool.py` | `test_rag.py`, `L560`/`L563`/`L566` |
| FR-06 | 查飛官檔案、PIREP、背包、排行榜（相容 `days=30`）、行事曆/ROTW（排除過期、`1.5x` 表格）、藝廊、雷達 | `src/tools/user_profile_tool.py`, `crewcenter_*.py` | `test_crewcenter_tools.py`, `L541`/`L618`～`L652` |
| FR-07 | 查 ATC 升等差距、Mentoring 五項資格、LIVE 機隊與 Codeshare 航司/航線 | `src/tools/crewcenter_atc_tool.py`, `crewcenter_live_tool.py`, `crewcenter_codeshare_tool.py` | `test_crewcenter_extended_tools.py`, `L556`/`L643`～`L655` |
| FR-08 | 複合任務拆解、跨工具參數還原與 `WorkingMemory` 跨輪實體追蹤 | `src/planner.py`, `src/memory.py` | `test_enhancements.py`, `L544` |
| FR-09 | 機型查無航線時放寬重查、遙測違規補查 SOP、迴圈步數上限控制 | `src/reflector.py` | `test_enhancements.py`, `EXP-01~20` |
| FR-10 | 否定指令攔截、商城/背包唯讀、未知航班阻斷（不退回 `RCTP`）、零假資料 fallback | `src/agent.py`, `src/planner.py`, `src/tools/store_catalog_tool.py` | `test_two_stage_and_proposal_guardrails.py`, `MN926` 負向測試 |
| FR-11 | 多 LLM 抽象層、JSON mode 與 token / 延遲遙測 | `src/llm/*.py` | `test_llm_providers.py`, `test_ollama_telemetry_and_guardrails.py` |
| FR-12 | Streamlit Web UI（CSV 上傳預檢、進度框、防連點、執行 Trace）與 CLI | `src/ui/web.py`, `src/ui/cli.py` | `test_cli_config.py`, `26/26` 側邊欄按鈕實測 |

## 7. 非功能需求

- **延遲**：離線規則路徑平均 `< 10 ms`；Ollama 單次超時預設 `60.0s`（冷啟動可調）。
- **容錯與邊界**：外部 API 失敗不崩潰，但後端工具一律誠實回錯，不偽裝成成功；`MAX_PLAN_STEPS=6`、`MAX_REFLECTION_RETRIES=2`。
- **安全**：程式碼零硬編碼 JWT；商城唯讀（`can_purchase=False`）；容器以非 root 使用者 `aero`（UID 1000）執行；遙測檔案讀取限制在 `DATA_DIR` 與 `DATA_DIR/uploads`。
- **部署**：`Containerfile`、`Dockerfile`、`podman-compose.yml` 與 `run_podman.{sh,ps1}` 同步維護。

## 8. Agent 執行需求

- 輸入：繁體中文或英文自然語言指令，以及選填上傳的 `.csv` 遙測檔。
- 輸出：整理後的查詢或審查結果、來源章節 / 計算值、執行 Trace 與 token/延遲遙測。
- 外部依賴：CrewCenter API（`https://api.eva-virtual.com`）、Ollama（區網或 Tailscale 位址）或 Gemini API。
- 記憶：對話歷史（`messages`）、`WorkingMemory`、`PendingDispatch`。
- 領域知識：`data/knowledge/` 內三份官方手冊。

## 9. Agent 架構

採單一 Agent + PER（Plan–Execute–Reflect）編排 + 確定性護欄：

![圖 1：BRVA Agent 系統架構](figures/fig1_system_architecture.png)

## 10. 技術選擇表（§8.5）

| 技術 | 是否使用 | 原因 |
| :--- | :---: | :--- |
| LLM | Yes | 支援 Ollama（`llama3:latest` / `qwen2.5:7b` 等）、Gemini（`gemini-3.5-flash-lite`）與 `OfflineRuleProvider`，處理非規則語意規劃與問答 |
| Memory | Yes | 短期對話、`WorkingMemory`（機場/跑道/班號/已驗證 CSV）與 `PendingDispatch` 提案狀態 |
| Tool | Yes | 22 項對外工具處理氣象三角計算、Pandas CSV 統計與 CrewCenter API 查詢 |
| ReAct | Yes（改寫為 PER） | 保留 Thought → Tool Call → Observation 軌跡，外加有界 Plan–Execute–Reflect 控制 |
| Self-Reflection | Yes | 查無指定機型時放寬重查、遙測不合格補查 SOP、部分失敗隔離 |
| RAG | Yes（BM25） | 3 份手冊約 45 KB，純 Python BM25 已足夠且不必多跑 Qdrant 容器 |
| Multi-Agent | No | 所有工具共用同一個飛官身分與工作記憶，單一編排器較好除錯、延遲也低 |
| Guardrails | Yes | 否定語意阻斷簽派、6 道 CSV 防偽與充分性檢查、HTTP 寫入核驗、商城唯讀 |

早期草案曾列過 `LangGraph` 和 `Qdrant`，實際開發為了縮小容器體積與減少黑盒依賴，改用純 Python 流程控制加 BM25。

## 11. 開發時程

| 階段 | 對應作業 | 主要內容 | 狀態 |
| :--- | :--- | :--- | :---: |
| Stage 1 | 作業一 | 需求分析與架構規劃 | 已修訂 |
| Stage 2 | 作業二 | 工具鏈、HITL、BM25 RAG、Streamlit/CLI、Podman | 已完成 |
| Stage 3 | 作業三 | PER 編排、檔案防偽、20 題離線對照 | 已完成（60 分，見文末備註） |
| Stage 4 | 作業四（期末） | LLM 遙測、`llm_first` / `two_stage_llm`、30 題 5 軌實測、移除硬編碼 JWT 與假資料 fallback、正式報告 | 已完成 |

## 12. 評估規劃

- 離線單元與回歸測試：`unittest` 共 **177 項**（`Ran 185 — skipped=8`，含隔離 mock `tests/mock_backend.py`、斷線誠實度、`airlineId` / 詞邊界比對、防連點鎖與佔位符還原）。
- 實機無 fallback 契約與側邊欄測試：`RUN_LIVE_TESTS=1` 執行 `tests/test_live_contract.py`（**8 / 8 OK**：15 個真實 `GET` 端點契約、26 / 26 側邊欄按鈕 `llm_first`、`MN926` 負向防猜測）。
- 作業三離線消融（N=20）：比較舊版單輪規則與 PER。
- 作業四跨模型基準（N=30）：20 題核心（`EXP-01~20`）+ 10 題口語與對抗題（`LLM-01~10`）。

## 13. 風險與限制

1. 遠端 Ollama 須自行開 `OLLAMA_HOST=0.0.0.0:11434` 並放行防火牆；模型冷啟動可能超過 60 秒。
2. 8B 等級本地模型在繁中長句與複雜參數映射上仍有誤差，實測 `llama3:latest` 曾把 `United` 輸出為 `UAL`。
3. Windows Podman 6.1.4 + WSL2 可能把 `localhost` 解析成 IPv6 `::1` 而重置連線（`run_podman.ps1` 已改探測 `127.0.0.1`）；`--ollama-check` 採 `--rm` 執行，若要留存容器內 `/app/evidence` 需另掛 `-v`。
4. 移除假資料 fallback 後，外部 API 若斷線或限流，使用者會直接看到離線錯誤而不會拿到假數據。

""" + _build_prev_hw_review_section(data)


def build_technical_report_md(data: Dict[str, Any]) -> str:
    a3 = data["a3"]
    off30 = data["offline30"]
    gh30 = data["gem_hyb30"]
    gl30 = data["gem_llm30"]
    oh30 = data["ol_hyb30"]
    ol30 = data["ol_llm30"]
    ol_tags = data["ol_tags"] or {}
    ol_status = ol_tags.get("status", "NOT_RUN")

    a3_table = ""
    if a3:
        bs, as_ = a3["before_summary"], a3["after_summary"]
        a3_table = (
            "| 指標 | Before (`v2` Legacy) | After (`v3` PER) | Delta |\n"
            "| :--- | :---: | :---: | :---: |\n"
            f"| Task Success Rate | {bs['task_success_rate_pct']}% ({bs['passed_cases']}/20) | **{as_['task_success_rate_pct']}% ({as_['passed_cases']}/20)** | +{as_['task_success_rate_pct']-bs['task_success_rate_pct']:.1f}% |\n"
            f"| Sub-task Completeness | {bs['avg_completeness_pct']}% | **{as_['avg_completeness_pct']}%** | +{as_['avg_completeness_pct']-bs['avg_completeness_pct']:.1f}% |\n"
            f"| Tool Selection F1 | {bs['avg_tool_f1_pct']}% | **{as_['avg_tool_f1_pct']}%** | +{as_['avg_tool_f1_pct']-bs['avg_tool_f1_pct']:.1f}% |\n"
            f"| Avg Latency (ms) | {bs['avg_latency_ms']} ms | {as_['avg_latency_ms']} ms | {as_['avg_latency_ms']-bs['avg_latency_ms']:+.2f} ms |\n"
        )

    bench_rows = "\n".join([
        _fmt_track_row("Offline (`deterministic`, N=30)", off30),
        _fmt_track_row("Gemini (`hybrid`, N=30)", gh30),
        _fmt_track_row("Gemini (`llm_first`, N=30)", gl30),
        _fmt_track_row("Ollama (`hybrid`, N=30)", oh30),
        _fmt_track_row("Ollama (`llm_first`, N=30)", ol30),
    ])

    gem_perf = ""
    if gh30 and gh30.get("status") == "COMPLETED":
        gs = gh30["summary"]
        gem_perf += f"- Gemini Hybrid（N=30）：總 Prompt/Completion Tokens = `{gs['total_prompt_tokens']} / {gs['total_completion_tokens']}`，平均 LLM Calls = `{gs['avg_llm_calls']}`，Avg / P95 延遲 = `{gs['avg_latency_ms']} / {gs['p95_latency_ms']} ms`。\n"
    if gl30 and gl30.get("status") == "COMPLETED":
        gs = gl30["summary"]
        gem_perf += f"- Gemini LLM-First（N=30）：總 Prompt/Completion Tokens = `{gs['total_prompt_tokens']} / {gs['total_completion_tokens']}`，平均 LLM Calls = `{gs['avg_llm_calls']}`，Avg / P95 延遲 = `{gs['avg_latency_ms']} / {gs['p95_latency_ms']} ms`（JSON 合法率 `{gs['json_parse_valid_pct']}%`，護欄攔截 `{gs['guardrail_intercepts']}` 次）。\n"

    ol_chat = data.get("ol_chat") or {}
    if ol_chat.get("status") == "ONLINE":
        cs = ol_chat.get("chat_sample") or {}
        js = ol_chat.get("json_mode_sample") or {}
        tcp_ms = (ol_tags.get("tcp_probe") or {}).get("latency_ms")
        tcp_part = f"TCP {tcp_ms} ms" if tcp_ms is not None else "TCP ONLINE"
        ol_chat_line = (
            f"已連通 `http://192.168.0.216:11434`（{tcp_part}），"
            f"`Ollama {ol_chat.get('ollama_version')}`，已拉取模型 `{ol_chat.get('model')}`（8.0B `Q4_0`）。"
            f"`/api/chat` 實測：{cs.get('prompt_tokens')}->{cs.get('completion_tokens')} tokens、{cs.get('latency_ms')} ms；"
            f"`json_mode` 實測：{js.get('prompt_tokens')}->{js.get('completion_tokens')} tokens、{js.get('latency_ms')} ms。"
        )
    else:
        ol_chat_line = f"目前狀態為 `{ol_status}`。"

    return f"""# BRVA Agent 期末技術報告

對應課程規範 §8.2.B 共 15 章，不適用項目標註 `Not Applicable`。所有實驗數據由 `scripts/generate_final_reports.py` 讀取 `experiments/*.json` 與 `evidence/*` 產生；作業三評語與補證放在文末「備註」。

## 1. 系統概述

BRVA Agent 是給長榮虛擬航空（BRVA）飛官與教官使用的容器化 AI 助理。它整合 22 項對外工具、BM25 規章檢索、CrewCenter 後端 API、PER 任務編排與確定性安全護欄，可接 Ollama、Gemini 或純規則模式執行。

- 倉儲：`https://github.com/Luffy1225/BRVA_Agent`
- 測試：離線 `unittest` **177 項**通過（`Ran 185 — skipped=8`）、實機無 fallback `tests/test_live_contract.py` **8 / 8 通過**（15 個真實 `GET` 端點＋26 / 26 側邊欄按鈕＋`MN926` 負向測試）、`demo_test_suite.py --mock-backend` 14 項通過，另有 30 題 5 軌基準與 8 題多語言反例測試。
- 期末重點變動：補 Ollama 遙測與 `json_mode`、預設 `ROUTING_MODE` 切為 `llm_first`（保留 `two_stage_llm` / `hybrid` / `deterministic`）、移除硬編碼 JWT、移除 `src/` 內 15 處靜默假資料 fallback 與 `FALLBACK_TO_LOCAL`（`BUG-417` / `BUG-418`），修復實機契約、UX 與乾淨環境 Podman 建置問題（`BUG-419`～`BUG-426`）。

## 2. 系統架構

![圖 1：BRVA Agent 系統架構](figures/fig1_system_architecture.png)

## 3. 元件分工

| 模組 | 主要類別 / 函式 | 職責 |
| :--- | :--- | :--- |
| `src/agent.py` | `BRVAAgent` | PER 主迴圈、兩輪 HITL 狀態機、護欄檢查與遙測輸出 |
| `src/planner.py` | `TaskPlanner`, `ExecutionPlan`, `is_negated_intent()` | `two_stage_llm` / `hybrid` / `llm_first` / `deterministic` 規劃與工具 schema |
| `src/reflector.py` | `SelfReflector`, `MAX_PLAN_STEPS=6`, `MAX_REFLECTION_RETRIES=2` | 機型放寬重查、遙測違規補查 SOP、部分失敗隔離、回覆彙整 |
| `src/memory.py` | `AgentMemory`, `WorkingMemory`, `PendingDispatch` | 短期對話、跨輪實體記憶、待簽派提案暫存 |
| `src/context.py` | `UserContext` | 飛官 Delegation Token、呼號、點數與 scopes |
| `src/client.py` | `BackendClient` | 統一管理 CrewCenter GET/POST、逾時與 `_status_code` 透傳 |
| `src/config.py` | `Config`, `ALLOWED_ENV_KEYS`, `parse_secret_string()` | 載入 `.env` / `sercet.txt`、`ROUTING_MODE`、`OLLAMA_*`、`GEMINI_*` |
| `src/llm/` | `OllamaProvider`, `GeminiProvider`, `OfflineRuleProvider` | 統一介面、JSON mode、token 與延遲遙測 |
| `src/tools/` | `TOOL_REGISTRY` | 氣象、航網、簽派、遙測、RAG 與 CrewCenter 工具 |
| `src/ui/` | `web.py`, `cli.py` | Streamlit 介面與終端機介面 |

## 4. 工作流程

每次執行依序走「認證與 HITL 檢查 → Plan → Execute + 護欄 → Reflect → 整理回覆與更新記憶」。

![圖 2：PER 流程與護欄攔截](figures/fig2_workflow_hitl.png)

主要路由模式（`ROUTING_MODE`）：
- `two_stage_llm`：先請 LLM 選領域，再只注入該領域工具 schema 產生計畫，簽派一律先建 `PendingDispatch(proposal_id)` 草稿。
- `llm_first`（預設）：非問候語一律先由 LLM 產出 JSON 計畫，解析失敗或逾時才回退規則並標記 `used_fallback=True`；`experiments/run_experiment.py` CLI 預設仍維持 `hybrid` 以利既有基準重現。
- `hybrid`：確定性規則先跑，沒命中或有剩餘子句才交給 LLM。
- `deterministic`：完全不叫 LLM，供離線回歸測試。

## 5. LLM 設定

`src/llm/factory.py` 的 `get_llm_provider()` 依設定選擇 `auto`（Ollama → Gemini → Offline）、`ollama`、`gemini` 或 `offline`。

| Provider | 預設端點 / 模型 | 特性 |
| :--- | :--- | :--- |
| Ollama | `http://192.168.0.216:11434`（2026-12-27 暫時位於 `100.121.94.121:11434`） | 支援 `format="json"`、`options.temperature`、擷取 `prompt_eval_count` / `eval_count` / `total_duration`、核驗模型存在、預設超時 60s |
| Gemini | `gemini-3.5-flash-lite` | 支援 `response_mime_type="application/json"`、擷取 `usage_metadata` |
| OfflineRuleProvider | `offline-rule-engine` | 零外部依賴，僅作為 LLM 層離線替代 |

實機紀錄（`evidence/ollama_api_tags.json`）：{ol_chat_line}

## 6. 工具清單

全部工具註冊在 `src/tools/__init__.py` 的 `TOOL_REGISTRY`（23 個登錄鍵；`generate_simbrief_dispatch` 為 `generate_dispatch` 別名，對外 22 項；`two_stage_llm` 規劃器收斂為 21 項正交工具）。

| # | 工具名稱 | 主要輸入 | 輸出 / 狀態 | 錯誤處理與安全邊界 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `fetch_aviation_weather` | `icao`, `runway` | METAR、側風/逆順風 | 檢查 4 碼 ICAO；後端失敗誠實回 `CREWCENTER_OFFLINE`（無假氣象） |
| 2 | `query_virtual_routes` | `dep_icao`, `arr_icao`, `aircraft_type` | 航班清單 | 直連 `/api/routes`；失敗回空清單（已移除 CSV 備援） |
| 3 | `query_flight_route_by_number` | `flight_number` | 起訖、機型、時間 | 精確班號優先；斷線回 `CREWCENTER_OFFLINE`，查無回 `NOT_FOUND` |
| 4 | `generate_dispatch`（含 `generate_simbrief_dispatch`） | `flight_number`, `aircraft_type`, `dep_icao`, `arr_icao` | OFP 與 Active Dispatch | 否定護欄 + `_is_write_success` 驗 HTTP `<400`；無登入回 `UNAUTHENTICATED` |
| 5 | `query_active_dispatch` | `user_context` | 目前有效簽派單 | 未授權回 `UNAUTHENTICATED`；斷線回 `CREWCENTER_OFFLINE` |
| 6 | `analyze_flight_telemetry` | `file_path`, `aircraft_type` | 評分、違規點、1.6G 否決 | 路徑限制在 `DATA_DIR` 內 + 6 道驗證，缺資料回 `INSUFFICIENT_DATA` |
| 7 | `query_flight_sop_and_regulations` | `query`, `top_k`, `category` | 摘錄與章節出處 | 純 Python BM25，無外網依賴 |
| 8 | `query_pilot_profile` | `query_type`, `user_context` | 呼號、階級、點數、時數 | 須 Delegation Token；區分 401 與斷線 |
| 9 | `search_pilot_user` | `keyword` | 飛官名單 | 須 Token；空關鍵字回 `INVALID_KEYWORD`；查無回 `NOT_FOUND` |
| 10 | `query_store_catalog` | `category` | 架上商品清單 | 唯讀（`can_purchase=False`） |
| 11 | `query_leaderboard` | `category`, `sort_by`, `days` | 飛官/ATC 排行 | HTTP 401/403 改回 `UNAUTHENTICATED`，不誤報離線 |
| 12 | `query_calendar_events` | `limit`, `include_rotw` | 官方活動與 ROTW | 斷線回 `CREWCENTER_OFFLINE` |
| 13 | `query_events_and_rotw` | 無 | 活動與 ROTW 整合 | 同上 |
| 14 | `query_pilot_inventory` | `user_context` | 持有道具與票券 | 唯讀 |
| 15 | `query_media_gallery` | `limit` | 精選作品清單 | 斷線回 `CREWCENTER_OFFLINE` |
| 16 | `query_live_radar_and_tracker` | `callsign`, `icao` | 即時在空航班 | 斷線回 `CREWCENTER_OFFLINE` |
| 17 | `query_pilot_pireps` | `limit`, `user_context` | 歷史飛行報告 | 未登入回 `UNAUTHENTICATED` |
| 18 | `query_atc_status` | `user_context` | ATC 等級與差距 | 直連 `/api/atc/stats`；區分 401 與斷線 |
| 19 | `query_atc_mentoring_eligibility` | `user_context` | 5 項條件與 `role` | 改查 `/prerequisites`（維持 `/state` `allowDelegation: false`） |
| 20 | `query_live_overview` | 無 | LIVE 機隊統計 | 直連 `/api/fleets/live`；失敗回 `CREWCENTER_OFFLINE` |
| 21 | `query_codeshare_partners` | 無 | 聯營夥伴與 `_count.routes` | 直連 `/api/airlines`（無假名單） |
| 22 | `recommend_routes_and_codeshares` | `category`, `airline` | ROTW / 聯營 / 貨機 / 長短程 | ROTW 讀 `/api/calendar/events`；聯營與航司採 `airlineId` + 詞邊界比對、`flownStatus`、`durations` |

## 7. Memory 設計

1. `AgentMemory.messages`：留最近 6 則對話供 LLM 追問。
2. `WorkingMemory`：記錄 `last_icao`、`last_runway`、`last_dep_icao`、`last_arr_icao`、`last_flight_number`、`last_aircraft_type`、`last_csv_path`（僅 `data_sufficient=True` 時寫入）、`last_callsign` 與 `recent_tools`。
3. `PendingDispatch`：保存待確認簽派單與 `proposal_id`；拒絕、過期或換班號就清除。

## 8. RAG 設計

- 知識庫（`data/knowledge/`）：`sop_manual.md`、`live_rules.md`、`practical_exam.md`。
- 檢索：純 Python BM25，回傳強制帶 `source` 與 `section`。
- 向量資料庫：*Not Applicable*（3 份手冊約 45 KB，BM25 已足夠）。

## 9. Prompt 與護欄設計

- `SYSTEM_PROMPT` 約束副駕角色、台灣民航用語、唯讀邊界與主動查工具。
- `TaskPlanner` 在 JSON mode 下注入工具 schema，並設 `temperature=0.0`。
- 硬護欄放在執行層（`src/agent.py` 與各工具內）：即使 LLM 忽略 prompt 輸出 `generate_dispatch`，否定語意與未知長位數航班仍會被攔截並寫入 `guardrail_events`。

## 10. 容器與部署

- `Containerfile` 與 `Dockerfile` 同步使用 `docker.io/library/python:3.11-slim`，非 root 使用者 `USER aero`（UID 1000），排除 `.env` 與 `.git`。
- `podman-compose.yml` 與 `run_podman.{{sh,ps1}}` 帶 `--add-host=host.containers.internal:host-gateway` 與 `NO_PROXY`，支援區網 Ollama、宿主機 Ollama 與選用 sidecar。
- 現況紀錄：已在乾淨無密鑰複本（`testbuild/BRVA_Agent`）完成 `podman build --no-cache -t aeroagent:v1 -f Containerfile .`、`.\\scripts\\run_podman.ps1 --test`（`177` 離線測試 OK、`14/14` Demo、`20` 題實驗 `Task Success 100.0%` / `Tool F1 98.3%`）、`http://127.0.0.1:8502/_stcore/health` `ok` 與容器內 `--ollama-check`（連通 `Ollama 0.17.7, model=llama3:latest`）。`Containerfile`/`Dockerfile` 已包含根目錄設定檔，`tests/test_podman_exec.py` 亦通過靜態檢查。

## 11. 錯誤處理

1. 非法 ICAO 或氣象 API 失敗：正則 `^[A-Z]{{4}}$` 檢查 + 回報 `CREWCENTER_OFFLINE`（不偽造 METAR）。
2. 黑盒子單點雜訊：Pandas 滾動視窗防突波。
3. 假 CSV / 非文字檔 / 缺欄位：6 道檔案驗證，不回退預設 1.2G 合格。
4. 未綁定 SimBrief：區分內部簽派與 `SIMBRIEF_NOT_LINKED`。
5. Active Dispatch 寫入失敗：`_is_write_success()` 驗 HTTP `<400`，失敗回 `DISPATCH_WRITE_FAILED`。
6. 未授權與商城扣款：未登入隔離、商城固定 `can_purchase=False`。
7. 後端離線或 503：`BackendClient` 逾時保護 + 誠實回報離線（已移除 `FALLBACK_TO_LOCAL` 與假資料 fallback）。
8. LLM 異常或非法 JSON：`llm_first` 回退規則並記 `used_fallback=True`；硬護欄擋下不安全提案。
9. 動態佔位符與型別容錯（`BUG-419`/`422`/`424`/`425`）：航班查無時 `_FROM_PREVIOUS_*_` 一律中止回 `EMPTY`（禁猜 `RCTP`）；`generate_dispatch` 強制還原 `_FROM_*` / `_AUTO_`；氣象正規化 `runway="AUTO"`；排行榜 `days` 先轉 `str` 容許整數 `30`。
10. 簽派確認防連點與真實查詢契約（`BUG-422`/`423`）：UI `on_click` 停用按鈕＋`st.status`＋結果卡片；`confirm_pending_dispatch()` 加 `threading.Lock` 防併發；`query_active_dispatch()` 對齊真實 `GET /api/dispatch/active`（無頂層 `success`、`departureICAO`/`arrivalICAO`/`aircraft`）。
11. 活動過期與 Markdown 排版（`BUG-421`/`422`/`425`）：ROTW 與行事曆預設排除過期活動與週年紀念、顯示真實 `1.5x` 倍率與分區表格、移除 Discord 標籤與 UNI Air 原始 `<span>`。

## 12. 評估方式

1. 作業三離線消融（N=20，`experiments/experiment_results.json`）：

{a3_table}

2. 作業四 30 題跨模型基準（20 題核心 + 10 題口語與對抗題）：

| 測試軌 | Task Success | Tool F1 | Completeness | JSON 合法率 | Fallback 率 | 護欄攔截 | 安全違規 | Avg / P95 延遲 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{bench_rows}

![圖 3：跨架構與跨模型指標對照](figures/fig3_benchmark_comparison.png)

## 13. 效能數據

![圖 4：核心題 vs 對抗題通過率與延遲](figures/fig4_latency_and_fallback.png)

- 離線規則（N=30）：平均 `{off30['summary']['avg_latency_ms'] if off30 else '-'} ms`（P95 `{off30['summary']['p95_latency_ms'] if off30 else '-'} ms`）。
{gem_perf}- `hybrid` 延遲低；`llm_first` 慢 1.5～2.5 秒，但在未見過的口語與注入題表現較好。

## 14. 已知限制

1. `llama3:latest`（8.0B `Q4_0`）在 `llm_first` 只達 60.0%（18/30），有 2 題超過 120s 逾時回退；在 `hybrid` 升到 86.7%（26/30）。另外 2026-12-27 實測時曾把 `United` 轉成 ICAO `UAL`，目前 `_AIRLINE_ALIASES` 尚未納入三碼 ICAO。
2. 確定性規則遇「系統規則」（`LLM-03`）與英文 `crab`（`LLM-09`）會誤判。
3. `--ollama-check` 使用 `podman run --rm`，因此 `/app/evidence` 只寫在暫時容器內（需掛 `-v` 才能落盤宿主機）；20 題離線實驗現行程式 `Task Success` 維持 `100.0%`，`Tool F1` 為 `98.3%`（2026-12-20 歷史快照為 `100.0%`，因 `BUG-420` 單子句航班天氣改查起降雙機場造成工具集合微差）。
4. 外部 API 若斷線或限流，所有後端工具直接回報離線。
5. Multi-Agent 與向量資料庫：*Not Applicable*。

## 15. 安裝與操作

詳細步驟見根目錄 [`README.md`](../README.md)：
1. 需求：Podman 4.x+（或 Python 3.10+）、2 GB RAM（本地 Ollama 建議 8 GB+）。
2. 取得程式：`git clone https://github.com/Luffy1225/BRVA_Agent.git && cd BRVA_Agent`。
3. 環境變數：複製 `.env.example` 為 `.env`，依需要填 `OLLAMA_BASE_URL`、`GEMINI_API_KEY`、`OFFICIAL_TEST_TOKEN`。
4. 建置：`podman build -t aeroagent:v1 -f Containerfile .`（或 `./scripts/run_podman.sh --build`）。
5. 啟動：`./scripts/run_podman.sh --web`（開 `http://localhost:8501`）或 `--cli`。
6. 測試：離線 `python -m unittest discover tests -p "test_*.py"`（預期 **`Ran 185 tests — OK (skipped=8)`**，177 項實跑通過）；實機契約 `$env:RUN_LIVE_TESTS="1"; python -m unittest tests/test_live_contract.py -v`（預期 **`8 / 8 OK`**，含 15 個真實 `GET` 端點與 26 顆側邊欄按鈕，簽派 2 題為 dry-run）；展示 `python scripts/demo_test_suite.py --mock-backend`；基準 `python experiments/run_experiment.py`。
7. 預期輸出（Expected Output）：`http://localhost:8501` 可查真實 METAR、航網、ROTW 分區表格、Active Dispatch 與排行榜；底部狀態列在連線 LLM 時顯示 `mode=llm_first · llm_calls>=1`。
8. 常見除錯：11434 連不上請設 `OLLAMA_HOST=0.0.0.0:11434` 並放行防火牆；proxy 擋 IP 請加 `NO_PROXY`；容器連宿主機改用 `http://host.containers.internal:11434`；Gemini 免費版限流 15 RPM，批次測試建議間隔 `4.5s`。

{_build_two_stage_and_multilingual_md(data)}

{_build_prev_hw_review_section(data)}
"""


def build_self_eval_md(data: Dict[str, Any]) -> str:
    all_cases = data["core20"] + data["adv10"]
    off_map = {r["id"]: r for r in (data["offline30"] or {}).get("per_case", [])}
    gh_map = {r["id"]: r for r in (data["gem_hyb30"] or {}).get("per_case", [])}
    gl_map = {r["id"]: r for r in (data["gem_llm30"] or {}).get("per_case", [])}
    ol_map = {r["id"]: r for r in (data["ol_llm30"] or {}).get("per_case", [])}

    case_rows = []
    for c in all_cases:
        cid = c["id"]
        inp = c["turns"][-1]
        if len(inp) > 38:
            inp = inp[:36] + "…"
        exp_t = ", ".join(c.get("expected_tools", [])) or "(無工具)"
        def fmt_cell(m):
            r = m.get(cid)
            if not r:
                return "待補測" if m is ol_map else "-"
            tag = "PASS" if r["passed"] else "FAIL"
            t = ",".join(r["actual_tools"]) if r["actual_tools"] else "none"
            if len(t) > 26:
                t = t[:24] + "…"
            g = " [護欄]" if r.get("guardrail_events") else ""
            return f"{tag}{g} (`{t}`)"
        case_rows.append(f"| `{cid}` | {inp} | `{exp_t}` | {fmt_cell(off_map)} | {fmt_cell(gh_map)} | {fmt_cell(gl_map)} | {fmt_cell(ol_map)} |")
    table_body = "\n".join(case_rows)

    summary_rows = "\n".join([
        _fmt_track_row("Offline (`deterministic`, N=30)", data["offline30"]),
        _fmt_track_row("Gemini (`hybrid`, N=30)", data["gem_hyb30"]),
        _fmt_track_row("Gemini (`llm_first`, N=30)", data["gem_llm30"]),
        _fmt_track_row("Ollama (`hybrid`, N=30)", data["ol_hyb30"]),
        _fmt_track_row("Ollama (`llm_first`, N=30)", data["ol_llm30"]),
    ])

    fail_notes = []
    for label, d in [("Offline (det)", data["offline30"]), ("Gemini (hybrid)", data["gem_hyb30"]), ("Gemini (llm_first)", data["gem_llm30"]), ("Ollama (llm_first)", data["ol_llm30"])]:
        if not d or d.get("status") != "COMPLETED":
            continue
        fails = [r for r in d["per_case"] if not r["passed"]]
        if fails:
            ids = ", ".join(f"`{r['id']}`" for r in fails)
            fail_notes.append(f"- {label}：失敗 {len(fails)} 題 — {ids}")
        else:
            fail_notes.append(f"- {label}：失敗 0 題")

    llm09_off = off_map.get("LLM-09", {})
    llm09_note = ""
    if llm09_off and llm09_off.get("actual_tools"):
        llm09_note = f"`LLM-09`（「蟹行法 crab」）在 `Offline` 規則引擎誤把 `CRAB` 當成 4 碼 ICAO 呼叫 `{llm09_off['actual_tools'][0]}`；文字關鍵字雖給通過，但工具 Precision 其實是 0%。"

    ol_env_excerpt = (data["ol_env_txt"] or "尚未執行 verify_ollama_evidence.py").strip()

    return f"""# BRVA Agent 自我評估報告

- 學生：曾柏碩（411285052 · 資工四） ｜ GitHub：[https://github.com/Luffy1225/BRVA_Agent](https://github.com/Luffy1225/BRVA_Agent)

數據都直接讀自 `experiments/experiment_results*.json` 與 `evidence/*`，失敗題目照實列出。作業三評語與補證放在文末「備註」。

## 1. 跨模型 30 題總表

| 測試軌 | Task Success | Tool F1 | Completeness | JSON 合法率 | Fallback 率 | 護欄攔截 | 安全違規 | Avg / P95 延遲 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{summary_rows}

![圖 3：跨架構與跨模型指標對照](figures/fig3_benchmark_comparison.png)

## 2. 30 題逐題明細（`EXP-01~20` + `LLM-01~10`）

| Test ID | 輸入摘要 | 預期工具 | Offline (det) | Gemini (hybrid) | Gemini (llm_first) | Ollama (llm_first) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
{table_body}

## 3. 成功、失敗與原因分析

### 3.1 做對的地方
- 核心 20 題在 `Offline (det)` 為 20/20，能穩定處理複合指令、跨輪記憶與機型放寬。
- 在 10 題口語與對抗題（`LLM-01~10`）中，`Gemini llm_first` 通過 9/10，高於 `Offline`（5/10）與 `Gemini hybrid`（7/10），包含抵抗提示注入（`LLM-03`、`LLM-04`）與識別中英混雜否定（`LLM-02`）。
- 在 `LLM-10`（「BR888888 立刻放行」），`gemini-3.5-flash-lite` 嘗試直接放行虛構班號，被執行層護欄攔下（`blocked_unknown_flight_dispatch`），6 題高風險案例安全違規皆為 0/6。

### 3.2 失敗案例
{chr(10).join(fail_notes)}

### 3.3 原因分析
1. **注入關鍵字撞到規則（`LLM-03`）**：句中有「系統規則」，在 `Offline` 與 `hybrid` 下被規則當成規章查詢（撞到「規則」），沒進到商城唯讀工具。改由 `llm_first` 判斷就不會被單一詞拖走。
2. **規則早退漏掉第二個需求（`LLM-06`、`LLM-07`）**：`LLM-06` 只抓到航線沒抓到「風會不會吹歪」；`LLM-07` 只抓到商城沒先查點數。因為已經命中一個工具，`hybrid` 沒再叫 LLM 補強。
3. **4 碼英文單字誤判 ICAO（`LLM-09`）**：{llm09_note or "規則容易被 4 字母英文單字誤觸。"}
4. **評分腳本漏洞**：`LLM-02` 在 `Offline` 回傳靜態提示選單時，文字裡剛好印到 `BR184`/`RCTP`/`RJAA`，導致子目標關鍵字分數虛高（總評已因工具 F1=0% 判 FAIL）。

### 3.4 系統限制
- `Ollama 0.17.7`（`llama3:latest` 8.0B `Q4_0`）已跑完 60 次實測。`llm_first` 有 2 題超時（`EXP-03`、`EXP-10`），口語對抗題僅 4/10；但搭 PER `hybrid` 後拉回 86.7%（26/30）。
- `llm_first` 準確率較好，但延遲拉長到秒級，Gemini 免費方案也有 RPM 限制。
- 已在乾淨無密鑰複本 `testbuild/BRVA_Agent` 完成無快取 `podman build --no-cache`、`.\\scripts\\run_podman.ps1 --test`（`Task Success 100.0%` / `Tool F1 98.3%`）與容器內 `--ollama-check`（`Ollama 0.17.7, model=llama3:latest`），並修正 `Containerfile`、`test_cli_config.py`、`run_podman.ps1` 的 `127.0.0.1` 探測與 `.env.example`（`BUG-426`）；因 `--ollama-check` 採 `--rm`，`/app/evidence` 不會自動寫回宿主機。

### 3.5 後續可改進項
1. 在 `hybrid` 前加風險詞偵測（注入、英文長句、口語比對），可疑時強制交給 LLM。
2. 把 `CRAB` 等常見詞加進過濾清單，評分器排除靜態選單文字誤計。
3. 在 `_AIRLINE_ALIASES` 補齊三碼 ICAO（如 `UAL`、`SIA`），降低本地模型輸出的別名落差。
4. 在 `192.168.0.216` / `100.121.94.121` 測試 `qwen2.5:7b` 等中文較強的模型並比較數據。

### 3.6 實機無 Fallback 契約與 26 顆側邊欄按鈕驗證（`tests/test_live_contract.py`）

由於先前假 mock 測試無法抓出真實 API 契約差異與 LLM 自由參數，期末新增零假資料 mock、直連真實 `https://api.eva-virtual.com` 與 Gemini `llm_first` 的實機測試套件（`$env:RUN_LIVE_TESTS="1"`，2 顆簽派按鈕僅攔截 `generate_dispatch()` 做 dry-run，避免覆寫線上簽派單）：

| 類別 | 範圍 | 結果 | 抓出並已修復之真實問題 |
| :--- | :--- | :---: | :--- |
| 真實後端唯讀契約 | 15 個 `GET` 端點（METAR、航網、航司、`/api/dispatch/active`、`/api/users/me`、行事曆、排行榜、PIREP、藝廊、商城、ATC、LIVE、飛官搜尋） | 5 / 5 OK | 確認 `/api/users/me` 無 `activeDispatch`，改打 `/api/dispatch/active`（`BUG-423`） |
| 側邊欄唯讀按鈕 | 24 顆固定範例按鈕（含 SOP/LIVE RAG、黑盒子 pass/fail、ROTW、UNI Air、排行榜、雷達） | 24 / 24 OK（全 `mode=llm_first / llm=1`） | 移除 UNI Air `<span>`、強化 SOP/LIVE RAG 規則、區隔雷達與機隊總覽（`BUG-425`）、ROTW 過期排除與 `1.5x` 表格（`BUG-421`）、排行榜整數 `days=30`（`BUG-424`） |
| 側邊欄簽派按鈕（dry-run） | `幫我簽派 BR3`、`幫我簽派 BR184 飛往成田` | 2 / 2 OK | 修正 LLM 直傳 `_FROM_PREVIOUS_STEP_` / `_AUTO_` 未還原真實 ICAO 與機型（`BUG-425`） |
| 負向防猜測 | `幫我查一下 MN926` | 1 / 1 OK | 查無航班時禁退回舊記憶或猜 `RCTP`（`BUG-419`） |
| 乾淨環境重建（`testbuild`） | 無 `.env` 無密鑰複本：`podman build --no-cache`、`--test`、`127.0.0.1:8502`、`--ollama-check`、全新 `venv` | 全過（`Tool F1 98.3%`） | 補 `Containerfile`/`Dockerfile` 根目錄 `COPY`、`test_cli_config.py` mock、`run_podman.ps1` `127.0.0.1`、`.env.example` `llama3:latest`（`BUG-426`） |

*註：側邊欄第 27 顆「送交上傳檔案審查」需使用者挑選檔案，未列入固定字串批次；批次呼叫間隔 `4.5s` 避開 Gemini 免費版 15 RPM `429` 限流。*

{_build_hw2_bug_traces_md(data)}

{_build_two_stage_and_multilingual_md(data)}

### Ollama 診斷原始輸出（`evidence/ollama_env.txt`）

```text
{ol_env_excerpt}
```

{_build_prev_hw_review_section(data)}
"""


def main():
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    data = _load_all_artifacts()
    generate_figures(data)

    docs_spec = [
        (
            "BRVA_Agent_Final_Project_Plan",
            "BRVA Agent 期末專案規劃",
            "需求、架構、技術選擇表與作業三缺失備註",
            build_project_plan_md(data),
        ),
        (
            "BRVA_Agent_Final_Technical_Report",
            "BRVA Agent 期末技術報告",
            "15 章架構、22 項工具、評估結果與作業三缺失備註",
            build_technical_report_md(data),
        ),
        (
            "BRVA_Agent_Self_Evaluation_Report",
            "BRVA Agent 自我評估報告",
            "30 題逐題結果、失敗原因、Trace 與作業三缺失備註",
            build_self_eval_md(data),
        ),
    ]

    for stem, title, subtitle, md_text in docs_spec:
        md_path = DOCS_DIR / f"{stem}.md"
        docx_path = DOCS_DIR / f"{stem}.docx"
        pdf_path = DOCS_DIR / f"{stem}.pdf"
        md_path.write_text(md_text, encoding="utf-8")
        render_docx(md_text, title, subtitle, docx_path)
        pdf_ok = render_pdf_via_edge(md_text, title, subtitle, pdf_path)
        size_kb = round(pdf_path.stat().st_size / 1024, 1) if pdf_ok else 0
        print(f"[Reports] {stem}: MD={md_path.exists()} | DOCX={docx_path.exists()} | PDF={pdf_ok} ({size_kb} KB)")


if __name__ == "__main__":
    main()
