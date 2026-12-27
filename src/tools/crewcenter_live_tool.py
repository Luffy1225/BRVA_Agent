from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field
from src.client import backend_client
from src.context import UserContext

class LiveOverviewInput(BaseModel):
    pass

def query_live_overview(user_context: Optional[UserContext] = None) -> Dict[str, Any]:
    """
    Queries the EVA Air Virtual LIVE operations overview (/live/overview).
    Returns real-time fleet statistics (airborne, on ground, maintenance, wait-landing),
    active in-flight airframes with routes, altitudes, ground speeds, progress, and ETAs.
    """
    token = user_context.delegation_token if (user_context and user_context.is_authenticated) else None

    # Fetch live fleet overview
    backend_res = backend_client.get("/api/fleets/live", user_token=token)

    # Strict live-backend policy: never fabricate fake fleet snapshot when backend is unreachable
    if not backend_res or not isinstance(backend_res, dict) or not backend_res.get("success"):
        offline_msg = "⚠️ 報告長官，目前無法連線至 CrewCenter LIVE 機隊營運 API (`/api/fleets/live`)，系統不會以假機隊數據替代，請稍後重試。"
        return {
            "status": "CREWCENTER_OFFLINE",
            "summary_metrics": {},
            "in_flight_count": 0,
            "on_ground_count": 0,
            "maintenance_count": 0,
            "total_fleet": 0,
            "active_flights": [],
            "summary": offline_msg,
            "summary_text": offline_msg,
        }

    # Support both legacy {summary, fleet} and live {data: ...} response shapes
    if isinstance(backend_res.get("data"), dict):
        summary_data = backend_res["data"].get("summary") or backend_res.get("summary") or {}
        fleet_list = backend_res["data"].get("fleet") or backend_res.get("fleet") or []
    elif isinstance(backend_res.get("data"), list):
        fleet_list = backend_res["data"]
        summary_data = backend_res.get("summary") or {
            "total": len(fleet_list),
            "inFlight": sum(1 for f in fleet_list if f.get("status") == "In Flight"),
            "onGround": sum(1 for f in fleet_list if f.get("status") == "On Ground"),
            "maintenance": sum(1 for f in fleet_list if str(f.get("status") or "").lower() == "maintenance"),
        }
    else:
        summary_data = backend_res.get("summary") or {}
        fleet_list = backend_res.get("fleet") or []

    total_count = summary_data.get("total", len(fleet_list))
    in_flight_count = summary_data.get("inFlight", 0)
    on_ground_count = summary_data.get("onGround", 0)
    maint_count = summary_data.get("maintenance", 0)

    in_flight_items = [f for f in fleet_list if f.get("status") == "In Flight"]
    if not in_flight_count:
        in_flight_count = len(in_flight_items)

    lines = [
        f"🌐 **長榮虛擬航空 LIVE 機隊營運總覽 (/live/overview)**\n",
        f"📊 **機隊即時營運指標**：",
        f"• 🛫 **在空巡航執飛**：`{in_flight_count} 架`",
        f"• 🅿️ **停機坪待命**：`{on_ground_count} 架`",
        f"• 🔧 **定檢維護中**：`{maint_count} 架`",
        f"• 📦 **總機隊規模**：`{total_count} 架` 註冊航機\n",
        f"📡 **即時在空巡航焦點航班 (Active Live Flights)**："
    ]

    for f in in_flight_items[:5]:
        reg = f.get("registration") or "B-EVA"
        ac = f.get("aircraftType") or "Aircraft"
        flt = f.get("flightNumber") or f.get("callsign") or "BR"
        pilot = f.get("pilotName") or f.get("captainName") or "機長執飛中"
        dep = f.get("originIcao") or "RCTP"
        arr = f.get("destinationIcao") or "RJAA"
        alt = f.get("altitude") or 0
        spd = f.get("speed") or 0
        prog = f.get("progressPercent") or 0
        ete = f.get("eteFormatted") or "飛行中"

        lines.append(
            f"• ✈️ **{flt}** ({reg} · {ac}) ｜ 飛官：`{pilot}`\n"
            f"  - 航線：`{dep}` 🛫 ➔ `{arr}` 🛬\n"
            f"  - 航電動態：高度 `{alt:,} ft` ｜ 地速 `{spd} kts` ｜ 航程進度 `{prog}%` (剩餘: `{ete}`)"
        )

    lines.append(
        "\n💡 **LIVE 營運規章提醒**：\n"
        "• 航機備降 (Wait-Landing) 原機長保護鎖為 60 分鐘，逾期開放接力認領。\n"
        "• 機位滑回後嚴禁連接空橋與地面車輛 (GSE)，以維護多人伺服器效能！"
    )

    summary_text = "\n".join(lines).strip()
    return {
        "status": "SUCCESS",
        "summary_metrics": summary_data,
        "in_flight_count": in_flight_count,
        "on_ground_count": on_ground_count,
        "maintenance_count": maint_count,
        "total_fleet": total_count,
        "active_flights": in_flight_items,
        "summary": summary_text,
        "summary_text": summary_text
    }
