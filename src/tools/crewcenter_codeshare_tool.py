import re
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field
from src.client import backend_client
from src.context import UserContext

class CodeshareQueryInput(BaseModel):
    category: Optional[str] = Field(None, description="推薦類型，如 'rotw' (每週精選雙倍哩程), 'codeshare' (聯營), 'popular' (熱門), 'long' (長程跨洋), 'short' (區域短程), 'cargo' (貨機)")
    airline: Optional[str] = Field(None, description="指定航空公司代碼或名稱，如 'UNI', 'B7', 'EVA', 'BR', 'UA', 'SQ'")
    dep_icao: Optional[str] = Field(None, description="出發機場 ICAO，如 'RCTP'")
    arr_icao: Optional[str] = Field(None, description="抵達機場 ICAO，如 'RJAA'")


def query_codeshare_partners(user_context: Optional[UserContext] = None) -> Dict[str, Any]:
    """
    Queries the list of official Codeshare airline partners and their fleet routes count.
    Strict live-backend policy: never returns hardcoded fake partners when backend is unreachable.
    """
    token = user_context.delegation_token if (user_context and user_context.is_authenticated) else None

    backend_res = backend_client.get("/api/airlines", params={"includeNonCodeshare": "false"}, user_token=token)
    if not backend_res or not isinstance(backend_res, dict) or not backend_res.get("success"):
        offline_msg = "⚠️ 報告長官，目前無法連線至 CrewCenter 航空公司 API (`/api/airlines`)，系統不會以假名單替代，請稍後重試。"
        return {
            "status": "CREWCENTER_OFFLINE",
            "total_codeshare_partners": 0,
            "partners": [],
            "summary": offline_msg,
            "summary_text": offline_msg,
        }

    partners = []
    raw_airlines = backend_res.get("data") or []
    for a in raw_airlines:
        if a.get("isCodeshare") or not a.get("isMain"):
            count_obj = a.get("_count") if isinstance(a.get("_count"), dict) else {}
            partners.append({
                "id": a.get("id"),
                "name": a.get("name", "Codeshare Airline"),
                "code": a.get("code", "XX"),
                "alliance": a.get("alliance") or "Star Alliance",
                "routes_count": int(count_obj.get("routes") or 0),
                "is_codeshare": True,
            })

    total_codeshares = len(partners)
    if total_codeshares == 0:
        empty_msg = "🤝 **長榮虛擬航空 · Codeshare 聯營夥伴總覽**\n\n目前後端資料庫中尚未登錄任何啟用中之 Codeshare 聯營合作夥伴。"
        return {
            "status": "SUCCESS",
            "total_codeshare_partners": 0,
            "partners": [],
            "summary": empty_msg,
            "summary_text": empty_msg,
        }

    lines = [
        f"🤝 **長榮虛擬航空 · 星空聯盟與聯營夥伴總覽 (Codeshare Network)**\n",
        f"目前長榮虛擬航空航網中共有 **{total_codeshares} 家** 官方 Codeshare 聯營合作航空公司：\n"
    ]

    for p in partners:
        c_code = p.get("code")
        c_name = p.get("name")
        c_alliance = p.get("alliance")
        routes_c = p.get("routes_count")
        lines.append(f"• **{c_name}** (`{c_code}`) ｜ 聯盟：`{c_alliance}` ｜ 聯營航線：約 `{routes_c}` 條")

    lines.append(
        "\n💡 **機長權益提醒**：執飛掛載 Codeshare 班號之航班，享有星空聯盟里程積累加成，並可於 Dispatch Center 直接簽派放行！"
    )

    summary_text = "\n".join(lines).strip()
    return {
        "status": "SUCCESS",
        "total_codeshare_partners": total_codeshares,
        "partners": partners,
        "summary": summary_text,
        "summary_text": summary_text
    }

_AIRLINE_ALIASES = [
    ({"ANA", "NH", "全日空", "ALL NIPPON"}, ("ANA", "ALL NIPPON", "全日空")),
    ({"UA", "UNITED", "聯合"}, ("UNITED", "聯合")),
    ({"SQ", "SINGAPORE", "星航", "新航", "新加坡"}, ("SINGAPORE", "新加坡")),
    ({"OZ", "ASIANA", "韓亞"}, ("ASIANA", "韓亞")),
    ({"TK", "TURKISH", "土耳其"}, ("TURKISH", "土耳其")),
    ({"NZ", "AIR NEW ZEALAND", "紐西蘭"}, ("NEW ZEALAND", "紐西蘭")),
    ({"AC", "AIR CANADA", "加拿大"}, ("AIR CANADA", "加拿大")),
    ({"LH", "LUFTHANSA", "漢莎"}, ("LUFTHANSA", "漢莎")),
    ({"BR", "EVA", "長榮"}, ("EVA AIR", "長榮")),
    ({"B7", "UNI", "立榮"}, ("UNI AIR", "立榮")),
]


def _term_matches(term: str, text: str) -> bool:
    """Word-boundary match for ASCII terms (prevents ANA matching Air C[ana]da / Asi[ana] or UNI matching [Uni]ted)."""
    if not term or not text:
        return False
    if term.isascii() and any(ch.isalnum() for ch in term):
        return bool(re.search(rf"(?<![A-Z0-9]){re.escape(term)}(?![A-Z0-9])", text))
    return term in text


def _resolve_airline_ids(
    airline_query: Optional[str],
    codeshare_only: bool,
    token: Optional[str],
) -> tuple[Optional[List[str]], bool]:
    """
    Resolves airline filter or codeshare_only into real backend airlineId values
    via GET /api/airlines?includeNonCodeshare=false.
    Returns (ids_or_none, backend_online).
    """
    res = backend_client.get("/api/airlines", params={"includeNonCodeshare": "false"}, user_token=token)
    if not res or not isinstance(res, dict) or not res.get("success"):
        return None, False

    raw_airlines = res.get("data") or []
    candidates = []
    for a in raw_airlines:
        if a.get("id") is None:
            continue
        if a.get("status") and str(a.get("status")).lower() != "active":
            continue
        is_cs = bool(a.get("isCodeshare") or not a.get("isMain"))
        if codeshare_only and not is_cs:
            continue
        count_obj = a.get("_count") if isinstance(a.get("_count"), dict) else {}
        if int(count_obj.get("routes") or 0) <= 0:
            continue
        candidates.append(a)

    if airline_query:
        q_up = airline_query.strip().upper()
        match_terms = [q_up]
        for triggers, expanded in _AIRLINE_ALIASES:
            if any(_term_matches(t, q_up) for t in triggers):
                match_terms.extend(expanded)
        matched = []
        for a in candidates:
            name_up = str(a.get("name") or "").upper()
            code_up = str(a.get("code") or "").upper()
            if any(_term_matches(term, name_up) or (code_up and term == code_up) for term in match_terms):
                matched.append(a)
        candidates = matched

    ids = [str(a["id"]) for a in candidates]
    return ids, True


def recommend_routes_and_codeshares(
    category: Optional[str] = None,
    airline: Optional[str] = None,
    dep_icao: Optional[str] = None,
    arr_icao: Optional[str] = None,
    user_context: Optional[UserContext] = None
) -> Dict[str, Any]:
    """
    Recommends virtual routes based on user preferences (e.g. 'codeshare', 'popular', 'long', 'short', 'cargo')
    or specific airline/codeshare partners (e.g. 'ANA', 'United', 'Singapore Airlines').
    """
    token = user_context.delegation_token if (user_context and user_context.is_authenticated) else None

    # 1. Check if user explicitly asked for ROTW (reads REAL /api/calendar/events; never returns hardcoded defaults)
    is_rotw_focused = False
    if category:
        cat_lower = category.lower().strip()
        if any(k in cat_lower for k in ["rotw", "每週", "當週", "雙倍", "加倍"]):
            is_rotw_focused = True

    if is_rotw_focused:
        if not token:
            unauth_msg = "⚠️ 長官，查詢即時 ROTW 活動行事曆 (`/api/calendar/events`) 需要先在側邊欄連結 CrewCenter 帳號。"
            return {
                "status": "UNAUTHENTICATED",
                "category": "rotw",
                "recommended_count": 0,
                "routes": [],
                "summary": unauth_msg,
                "summary_text": unauth_msg,
            }
        cal_res = backend_client.get("/api/calendar/events", params={"includeRotw": "true", "limit": "20"}, user_token=token)
        if isinstance(cal_res, dict) and cal_res.get("_status_code") in (401, 403):
            unauth_msg = "⚠️ 長官，您的授權碼無效或權限不足，無法讀取 CrewCenter 行事曆 (`/api/calendar/events`)。"
            return {
                "status": "UNAUTHENTICATED",
                "category": "rotw",
                "recommended_count": 0,
                "routes": [],
                "summary": unauth_msg,
                "summary_text": unauth_msg,
            }
        if not cal_res or not isinstance(cal_res, dict) or not cal_res.get("success"):
            offline_msg = "⚠️ 報告長官，目前無法連線至 CrewCenter 行事曆 API (`/api/calendar/events`)，系統不會以寫死的 ROTW 清單替代，請稍後重試。"
            return {
                "status": "CREWCENTER_OFFLINE",
                "category": "rotw",
                "recommended_count": 0,
                "routes": [],
                "summary": offline_msg,
                "summary_text": offline_msg,
            }

        from src.tools.crewcenter_calendar_tool import format_rotw_summary, is_event_active, is_rotw_event

        events = cal_res.get("data") or []
        rotw_events = [
            ev for ev in events
            if is_rotw_event(ev) and is_event_active(ev)
        ]
        if not rotw_events:
            empty_msg = "🌟 **長榮航網 · ROTW 當週精選航線**\n\n目前 CrewCenter 官方行事曆中暫無進行中之 ROTW 活動。"
            return {
                "status": "NOT_FOUND",
                "category": "rotw",
                "recommended_count": 0,
                "routes": [],
                "summary": empty_msg,
                "summary_text": empty_msg,
            }

        summary_text, extracted_routes = format_rotw_summary(rotw_events)
        return {
            "status": "SUCCESS",
            "category": "rotw",
            "recommended_count": len(extracted_routes),
            "routes": extracted_routes,
            "events": rotw_events[:5],
            "summary": summary_text,
            "summary_text": summary_text,
        }

    # Query backend routes aligned with brva_backend GET /api/routes contract
    # (airlineId, dept, arr, flownStatus, durations, limit).
    cat_clean = (category or "").lower().strip()
    is_codeshare_cat = any(k in cat_clean for k in ("codeshare", "聯營"))
    is_cargo_cat = any(k in cat_clean for k in ("cargo", "貨機", "貨運"))
    is_long_cat = any(k in cat_clean for k in ("long", "長程", "跨洋"))
    is_short_cat = any(k in cat_clean for k in ("short", "短程"))

    params: Dict[str, Any] = {"limit": 50}
    if dep_icao:
        params["dept"] = dep_icao.strip().upper()
    if arr_icao:
        params["arr"] = arr_icao.strip().upper()
    if is_cargo_cat:
        params["flownStatus"] = "cargo"
    if is_long_cat:
        params["durations"] = "gt10"
    elif is_short_cat:
        params["durations"] = "lt2"

    if airline or is_codeshare_cat:
        airline_ids, airlines_online = _resolve_airline_ids(
            airline_query=airline,
            codeshare_only=is_codeshare_cat and not airline,
            token=token,
        )
        if not airlines_online:
            offline_msg = "⚠️ 報告長官，目前無法連線至 CrewCenter 航空公司 API (`/api/airlines`)，無法解析聯營夥伴 `airlineId`，請稍後重試。"
            return {
                "status": "CREWCENTER_OFFLINE",
                "recommended_count": 0,
                "routes": [],
                "summary": offline_msg,
                "summary_text": offline_msg,
            }
        if not airline_ids:
            tag_desc = f"條件：{airline or category or 'codeshare'}"
            empty_msg = f"🧭 **長榮航網推薦查詢 ({tag_desc})**\n\n目前 `/api/airlines` 中查無啟用中且具有航線的符合夥伴。"
            return {
                "status": "NOT_FOUND",
                "recommended_count": 0,
                "routes": [],
                "summary": empty_msg,
                "summary_text": empty_msg,
            }
        params["airlineId"] = ",".join(airline_ids)

    backend_res = backend_client.get("/api/routes", params=params, user_token=token)
    if not backend_res or not isinstance(backend_res, dict) or not backend_res.get("success"):
        offline_msg = "⚠️ 報告長官，目前無法連線至 CrewCenter 航網 API (`/api/routes`)，系統不會以假航線清單替代，請稍後重試。"
        return {
            "status": "CREWCENTER_OFFLINE",
            "recommended_count": 0,
            "routes": [],
            "summary": offline_msg,
            "summary_text": offline_msg,
        }

    filtered = []
    raw_routes = backend_res.get("data") or backend_res.get("routes") or []
    for r in raw_routes:
        al = r.get("airline") or {}
        al_name = al.get("name") if isinstance(al, dict) else "長榮航空"
        r_fn = r.get("routeNumber") or r.get("flightNumber") or "BR"
        ac_val = r.get("aircraft") or "B78X"
        if isinstance(ac_val, list):
            ac_val = ", ".join(ac_val)
        dep_obj = r.get("departureAirport") if isinstance(r.get("departureAirport"), dict) else {}
        arr_obj = r.get("arrivalAirport") if isinstance(r.get("arrivalAirport"), dict) else {}
        dep_code = r.get("departureICAO", "")
        arr_code = r.get("arrivalICAO", "")
        is_cs = bool(isinstance(al, dict) and (al.get("isCodeshare") or al.get("isMain") is False))
        filtered.append({
            "flight_number": r_fn,
            "dep": dep_code,
            "dep_name": r.get("originCity") or dep_obj.get("name") or r.get("deptAirport") or dep_code,
            "arr": arr_code,
            "arr_name": r.get("destinationCity") or arr_obj.get("name") or r.get("arrAirport") or arr_code,
            "aircraft": ac_val,
            "duration": r.get("flightTime") or "N/A",
            "airline": al_name,
            "type": "codeshare" if is_cs else str(r.get("routeType") or "regular").lower(),
            "multiplier": "依後端活動規範",
        })

    if not filtered:
        tag_desc = f"條件：{airline or category or '精選推薦'}"
        empty_msg = f"🧭 **長榮航網推薦查詢 ({tag_desc})**\n\n後端 `/api/routes` 目前查無符合上述條件的航班。"
        return {
            "status": "NOT_FOUND",
            "recommended_count": 0,
            "routes": [],
            "summary": empty_msg,
            "summary_text": empty_msg,
        }

    # Format result markdown
    tag_desc = f" · 條件：{airline or category or '精選推薦'}"
    lines = [
        f"🧭 **長榮航網精選推薦與聯營航線 (Route Recommendations{tag_desc})**\n",
        f"為機長推薦以下熱門與聯營班次，均支援 CrewCenter 直接簽派與 OFP 放行：\n"
    ]

    for idx, r in enumerate(filtered[:6], 1):
        fn = r.get("flight_number")
        dep = r.get("dep")
        dep_n = r.get("dep_name", dep)
        arr = r.get("arr")
        arr_n = r.get("arr_name", arr)
        ac = r.get("aircraft")
        dur = r.get("duration")
        al = r.get("airline")
        mul = r.get("multiplier", "1.0x")

        lines.append(
            f"**{idx}. 航班：`{fn}`** ｜ `{al}`\n\n"
            f"- 航線起訖：**{dep} ({dep_n}) → {arr} ({arr_n})**\n"
            f"- 推薦機型：`{ac}` ｜ 預估飛行時間：`{dur}`\n"
            f"- 營運加成：{mul}\n"
        )

    lines.append(
        "👉 **機長快速操作**：若有心儀的航線，您可以直接對我說「**幫我簽派 BR184**」或「**執飛 BR012**」，我將立刻為您生成 SimBrief 計畫！"
    )

    summary_text = "\n".join(lines).strip()
    return {
        "status": "SUCCESS",
        "recommended_count": len(filtered[:6]),
        "routes": filtered[:6],
        "summary": summary_text,
        "summary_text": summary_text
    }
