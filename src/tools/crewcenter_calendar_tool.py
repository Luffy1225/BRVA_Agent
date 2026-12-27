import re
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from src.client import backend_client
from src.context import UserContext

class CalendarInput(BaseModel):
    limit: Optional[int] = Field(5, description="查詢筆數限制，預設 5 筆")
    include_rotw: Optional[bool] = Field(True, description="是否包含每週精選航線 (ROTW)")
    include_expired: Optional[bool] = Field(False, description="是否包含已過期活動，預設 False")


def _parse_iso_dt(iso_str: Optional[str]) -> Optional[datetime]:
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def is_event_active(ev: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    """Returns False if event endTime is strictly in the past (UTC)."""
    end_dt = _parse_iso_dt(ev.get("endTime"))
    if end_dt is None:
        return True
    ref_now = now or datetime.now(timezone.utc)
    return end_dt >= ref_now


def is_rotw_event(ev: Dict[str, Any]) -> bool:
    meta = ev.get("metadata") or {}
    return bool(meta.get("isROTW")) or "ROTW" in str(ev.get("title", "")).upper()


def _extract_rotw_flights(text: str) -> List[str]:
    """Extracts EVA/UNI and Codeshare flight numbers from cleaned ROTW text."""
    found: List[str] = []
    seen = set()
    # Route-line pattern: "AI155 |VIDP-EHAM| 08:00" or "4Y207 |HEGN-EDDF| 04:00"
    for m in re.finditer(r"(?<![A-Z0-9])([A-Z0-9]{2}\d{1,4})\s*\|[A-Z]{4}-[A-Z]{4}", text.upper()):
        fn = m.group(1)
        if fn not in seen:
            seen.add(fn)
            found.append(fn)
    # Also catch EVA/UNI/B7xxxx mentions in prose (e.g. mock ROTW descriptions)
    for m in re.finditer(r"(?<![A-Z0-9])((?:BR|B7|EVA)\s?\d{1,4})(?![A-Z0-9])", text.upper()):
        fn = m.group(1).replace(" ", "")
        if fn not in seen:
            seen.add(fn)
            found.append(fn)
    return found


def clean_rotw_markdown(raw_desc: Optional[str], title: str = "") -> str:
    """Cleans Discord custom emojis/mentions from ROTW description while keeping route lines intact."""
    if not raw_desc or not raw_desc.strip():
        return ""
    text = raw_desc.strip()
    text = re.sub(r"<a?:\w+:\d+>", "", text)
    text = re.sub(r"<[@#]&?\d+>", "", text)
    text = re.sub(r"```[\s\S]*?```", "", text)
    title_lower = title.strip().lower()
    cleaned_lines: List[str] = []
    for raw_line in text.splitlines():
        line = re.sub(r"^[#>\s]+", "", raw_line).strip()
        line = re.sub(r"\s+", " ", line)
        if not line or set(line).issubset({"-", "=", "*", "#", ":", "|", " ", "—", "_"}):
            continue
        if title_lower and line.lower() == title_lower:
            continue
        if line.upper() == "EVA AIR":
            continue
        cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def format_rotw_summary(rotw_events: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
    """Formats active ROTW events as clean Markdown tables grouped by region (no single-newline collapse)."""
    blocks: List[str] = ["### 🌟 ROTW 每週精選航線（即時行事曆）"]
    extracted_routes: List[Dict[str, Any]] = []
    route_line_re = re.compile(
        r"^([A-Z0-9]{2}\d{1,4})\s*\|\s*([A-Z]{4}(?:-[A-Z]{4})+)\s*\|\s*([\d:/hHmM]+)",
        re.IGNORECASE,
    )

    for ev in rotw_events[:5]:
        title = ev.get("title") or "ROTW 精選活動"
        meta = ev.get("metadata") or {}
        mult = meta.get("currentMultiplier")
        mult_str = f"`{mult}x`" if mult is not None else "依活動公告"
        start_fmt = _format_iso_date(ev.get("startTime"))
        end_fmt = _format_iso_date(ev.get("endTime"))
        cleaned_desc = clean_rotw_markdown(ev.get("description"), title=title)
        flt_nums = _extract_rotw_flights(f"{title}\n{cleaned_desc}")
        if flt_nums:
            for fn in flt_nums:
                extracted_routes.append({"flight_number": fn, "title": title})
        else:
            extracted_routes.append({"flight_number": None, "title": title})

        ev_lines: List[str] = [f"#### {title}"]
        meta_parts = [f"**期間**：`{start_fmt}` – `{end_fmt}`", f"**倍率**：{mult_str}"]
        if flt_nums:
            meta_parts.append(f"**共** `{len(flt_nums)}` **班**")
        ev_lines.append(" ｜ ".join(meta_parts))

        # Parse cleaned description into region sections + route tables + prose notes
        current_section: Optional[str] = None
        section_rows: Dict[str, List[Tuple[str, str, str]]] = {}
        section_order: List[str] = []
        notes: List[str] = []

        for raw_line in cleaned_desc.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            m = route_line_re.match(line)
            if m:
                sec = current_section or "精選航線"
                if sec not in section_rows:
                    section_rows[sec] = []
                    section_order.append(sec)
                fn = m.group(1).upper()
                leg = m.group(2).upper().replace("-", " → ")
                dur = m.group(3)
                section_rows[sec].append((fn, leg, dur))
                continue
            # Clean bold markers for section heading detection
            plain = re.sub(r"[*_]+", "", line).strip()
            if plain.lower().endswith("routes") or plain in ("亞洲航線", "美洲航線", "歐洲航線", "聯營航線"):
                current_section = plain
                continue
            notes.append(line)

        if section_order:
            for sec in section_order:
                rows = section_rows[sec]
                table_lines = [
                    f"**{sec}**（{len(rows)} 班）",
                    "",
                    "| 航班 | 航線 | 飛行時間 |",
                    "| :--- | :--- | :--- |",
                ]
                for fn, leg, dur in rows:
                    table_lines.append(f"| `{fn}` | `{leg}` | `{dur}` |")
                ev_lines.append("\n".join(table_lines))

        if notes:
            ev_lines.append("\n\n".join(f"> {n}" for n in notes))

        blocks.append("\n\n".join(ev_lines))

    return "\n\n".join(blocks).strip(), extracted_routes


def _format_iso_date(iso_str: Optional[str]) -> str:
    if not iso_str:
        return "未定"
    try:
        clean_str = iso_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_str)
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return str(iso_str)[:16]

def _clean_and_summarize_markdown(raw_desc: Optional[str], title: str = "", max_chars: int = 90) -> str:
    """
    Cleans raw Markdown, Discord custom emojis, channel tags, mentions, and multiline headers.
    Produces a crisp, single-line human-readable summary that won't break Markdown rendering.
    """
    if not raw_desc or not raw_desc.strip():
        if "ROTW" in title.upper():
            return "長榮虛擬航空每週精選推薦航線 (ROTW)，歡迎全體機長領取執飛！"
        return "官方排定活動日程，詳情請參閱 CrewCenter 活動專頁。"

    text = raw_desc.strip()

    # 1. Strip Discord custom emojis <:name:id> and <a:name:id>
    text = re.sub(r'<a?:\w+:\d+>', '', text)

    # 2. Strip Discord channel/user/role mentions <#123>, <@123>, <@&123>
    text = re.sub(r'<[@#]&?\d+>', '', text)

    # 3. Strip code blocks and inline code
    text = re.sub(r'```[\s\S]*?```', '', text)
    text = re.sub(r'`([^`]+)`', r'\1', text)

    # 4. Strip Markdown images and links ![alt](url) -> "" and [text](url) -> text
    text = re.sub(r'!\[([^\]]*)\]\([^)]+\)', '', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    text = re.sub(r'https?://\S+', '', text)

    # 5. Strip Markdown headers (# Header), blockquotes (> quote), list bullets
    text = re.sub(r'^[#>\-\*_\s\d\.]+', '', text, flags=re.MULTILINE)

    # 6. Strip bold/italic/strikethrough markers **bold**, *italic*, ~~strike~~
    text = re.sub(r'[*_~]{1,3}', '', text)

    # 7. Split into lines, filter out empty lines or repetitive title echoes
    clean_parts = []
    title_lower = title.strip().lower()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        # Filter empty or divider lines
        if not line or set(line).issubset({'-', '=', '*', '#', ':', '|', ' ', '—', '_'}):
            continue
        # Skip line if it just repeats the event title
        if title_lower and (line.lower() == title_lower or line.lower().startswith(title_lower)):
            continue
        # Clean trailing colons or bullets
        line = re.sub(r'^[:\-\*•\s]+', '', line)
        if line:
            clean_parts.append(line)

    # Join into a single clean line
    clean_text = " ｜ ".join(clean_parts).strip()
    clean_text = re.sub(r'\s+', ' ', clean_text).strip()

    if not clean_text:
        if "ROTW" in title.upper():
            return "長榮虛擬航空每週精選推薦航線 (ROTW)，歡迎全體機長領取執飛！"
        return "官方排定活動日程，詳情請參閱 CrewCenter 活動專頁。"

    if len(clean_text) > max_chars:
        clean_text = clean_text[:max_chars - 3].rstrip() + "..."

    return clean_text

def query_calendar_events(
    limit: int = 5,
    include_rotw: bool = True,
    include_expired: bool = False,
    user_context: Optional[UserContext] = None
) -> Dict[str, Any]:
    """
    Retrieves upcoming/ongoing official events, group flights, maintenance windows, and Route of the Week (ROTW).
    Excludes expired events by default and prioritizes active ROTW events.
    """
    user_token = user_context.delegation_token if (user_context and user_context.is_authenticated) else None
    fetch_limit = limit if include_expired else max(limit * 4, 20)
    params = {
        "limit": fetch_limit,
        "includeRotw": str(include_rotw).lower()
    }
    res = backend_client.get("/api/calendar/events", params=params, user_token=user_token)

    # Handle CrewCenter Connection Offline
    if not res or not isinstance(res, dict) or not res.get("success"):
        offline_msg = "⚠️ 報告長官，目前似乎無法連線到 CrewCenter 伺服器（連線逾時或伺服器維護中），無法取得官方活動日程與行事曆，請稍後再次嘗試。"
        return {
            "status": "CREWCENTER_OFFLINE",
            "events_count": 0,
            "events": [],
            "summary": offline_msg,
            "summary_text": offline_msg
        }

    raw_events: List[Dict[str, Any]] = res.get("data") or []
    now_utc = datetime.now(timezone.utc)
    if include_expired:
        events = list(raw_events)
    else:
        events = [ev for ev in raw_events if is_event_active(ev, now=now_utc)]

    # Sort: active ROTW first, then currently ongoing events, then earliest startTime
    def _sort_key(ev: Dict[str, Any]):
        rotw_rank = 0 if is_rotw_event(ev) else 1
        start_dt = _parse_iso_dt(ev.get("startTime"))
        end_dt = _parse_iso_dt(ev.get("endTime"))
        ongoing_rank = 0 if (start_dt and start_dt <= now_utc and (end_dt is None or end_dt >= now_utc)) else 1
        ts = start_dt.timestamp() if start_dt else float("inf")
        return (rotw_rank, ongoing_rank, ts)

    events.sort(key=_sort_key)
    events = events[:limit]

    if not events:
        text = "📅 **長榮虛擬航空 (BRVA) 官方行事曆**\n\n目前近期暫無進行中或即將到來的官方活動，請關注 Discord `#announcements` 最新公告！"
        return {
            "status": "SUCCESS",
            "events_count": 0,
            "events": [],
            "summary": text,
            "summary_text": text
        }

    lines = [
        f"📅 **長榮虛擬航空 (BRVA) 官方行事曆與近期活動 ({len(events)} 筆)**",
        ""
    ]

    for ev in events:
        title = ev.get("title") or "活動通知"
        raw_desc = ev.get("description") or ""
        start_fmt = _format_iso_date(ev.get("startTime"))
        end_fmt = _format_iso_date(ev.get("endTime"))
        author = ev.get("authorName") or "BRVA Staff"
        is_joined = ev.get("is_joined", False)
        status_tag = " `[已報名]`" if is_joined else ""

        meta = ev.get("metadata") or {}
        is_rotw = is_rotw_event(ev)
        icon = "🌟" if is_rotw else "🛫"
        mult = meta.get("currentMultiplier")
        mult_info = f" ｜ 倍率：`{mult}x`" if mult is not None else ""

        if is_rotw:
            rotw_md, _ = format_rotw_summary([ev])
            # Drop the outer header line when nested inside calendar list
            rotw_body = rotw_md.split("\n\n", 1)[1] if "\n\n" in rotw_md else rotw_md
            lines.append(rotw_body)
        else:
            lines.append(f"• {icon} **{title}**{status_tag}")
            lines.append(f"  - 時間：`{start_fmt}` 至 `{end_fmt}`{mult_info}")
            lines.append(f"  - 主辦：`{author}`")
            clean_summary = _clean_and_summarize_markdown(raw_desc, title=title, max_chars=85)
            lines.append(f"  - 摘要：{clean_summary}")
        lines.append("")

    lines.append("💡 *提示：點擊側邊欄【🌐 前往 CrewCenter】即可進入活動專頁查看完整航路與詳細簡報。*")

    summary_text = "\n".join(lines).strip()
    return {
        "status": "SUCCESS",
        "events_count": len(events),
        "events": events,
        "summary": summary_text,
        "summary_text": summary_text
    }


def query_events_and_rotw(user_context: Optional[UserContext] = None) -> Dict[str, Any]:
    """
    Returns active ROTW (Route of the Week) routes with actual multiplier first,
    plus any other non-expired upcoming/ongoing official events (excludes expired anniversaries).
    """
    user_token = user_context.delegation_token if (user_context and user_context.is_authenticated) else None
    res = backend_client.get("/api/calendar/events", params={"limit": 20, "includeRotw": "true"}, user_token=user_token)

    if not res or not isinstance(res, dict) or not res.get("success"):
        offline_msg = "⚠️ 報告長官，目前似乎無法連線到 CrewCenter 伺服器（連線逾時或伺服器維護中），無法取得本週 ROTW 與官方活動，請稍後再次嘗試。"
        return {
            "status": "CREWCENTER_OFFLINE",
            "events_count": 0,
            "events": [],
            "rotw_routes": [],
            "summary": offline_msg,
            "summary_text": offline_msg,
        }

    now_utc = datetime.now(timezone.utc)
    active_events = [ev for ev in (res.get("data") or []) if is_event_active(ev, now=now_utc)]
    rotw_events = [ev for ev in active_events if is_rotw_event(ev)]
    other_events = [
        ev for ev in active_events
        if not is_rotw_event(ev) and (ev.get("metadata") or {}).get("type") != "anniversary"
    ]

    sections: List[str] = []
    extracted_routes: List[Dict[str, Any]] = []

    if rotw_events:
        rotw_text, extracted_routes = format_rotw_summary(rotw_events)
        sections.append(rotw_text)
    else:
        sections.append("🌟 **長榮航網 · ROTW 當週精選航線**\n\n目前 CrewCenter 官方行事曆中暫無進行中之 ROTW 活動。")

    if other_events:
        other_lines = ["📅 **其他進行中／近期活動**"]
        for ev in other_events[:3]:
            title = ev.get("title") or "活動通知"
            start_fmt = _format_iso_date(ev.get("startTime"))
            end_fmt = _format_iso_date(ev.get("endTime"))
            mult = (ev.get("metadata") or {}).get("currentMultiplier")
            mult_info = f" ｜ 倍率：`{mult}x`" if mult is not None else ""
            other_lines.append(f"• 🛫 **{title}**（`{start_fmt}` 至 `{end_fmt}`{mult_info}）")
        sections.append("\n".join(other_lines))

    summary_text = "\n\n".join(sections).strip()
    ordered_events = rotw_events + other_events[:3]
    return {
        "status": "SUCCESS",
        "events_count": len(ordered_events),
        "events": ordered_events,
        "rotw_routes": extracted_routes,
        "summary": summary_text,
        "summary_text": summary_text,
    }
