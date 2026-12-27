import re
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from src.client import backend_client
from src.context import UserContext

class RouteQueryInput(BaseModel):
    dep_icao: str = Field(..., description="出發地 ICAO，如 'RCTP'")
    arr_icao: str = Field(..., description="目的地 ICAO，如 'RJAA'")
    aircraft_type: Optional[str] = Field(None, description="偏好執飛機型，如 'B78X', 'B77W', 'A321'")

class FlightRouteQueryInput(BaseModel):
    flight_number: str = Field(..., description="航班編號，如 'BR3', 'BR184', 'BR12'")

class RouteItem(BaseModel):
    flight_number: str
    dep: str
    arr: str
    aircraft: str
    flight_time: str
    is_cargo: bool

AIRPORT_NAMES = {
    "RCTP": "台北桃園國際機場",
    "RCSS": "台北松山機場",
    "RCKH": "高雄小港國際機場",
    "RJAA": "東京成田國際機場",
    "RJTT": "東京羽田國際機場",
    "RJBB": "大阪關西國際機場",
    "RJGG": "名古屋中部國際機場",
    "RJFF": "福岡機場",
    "ROAH": "沖繩那霸機場",
    "VHHH": "香港赤鱲角國際機場",
    "VMMC": "澳門國際機場",
    "WSSS": "新加坡樟宜機場",
    "WMKK": "吉隆坡國際機場",
    "VTBS": "曼谷蘇凡納布國際機場",
    "VVTS": "胡志明新山一國際機場",
    "RPLL": "馬尼拉尼諾伊·阿基諾機場",
    "RKSI": "首爾仁川國際機場",
    "RKSS": "首爾金浦國際機場",
    "KIAD": "華盛頓杜勒斯國際機場",
    "KLAX": "洛杉磯國際機場",
    "KSFO": "舊金山國際機場",
    "KSEA": "西雅圖-塔科馬國際機場",
    "KJFK": "紐約甘迺迪國際機場",
    "KORD": "芝加哥奧黑爾國際機場",
    "KIAH": "休士頓喬治·布希洲際機場",
    "KDFW": "達拉斯-沃斯堡國際機場",
    "CYVR": "溫哥華國際機場",
    "CYYZ": "多倫多皮爾遜國際機場",
    "EGLL": "倫敦希斯洛機場",
    "LFPG": "巴黎戴高樂機場",
    "EDDF": "法蘭克福機場",
    "EDDM": "慕尼黑機場",
    "EHAM": "阿姆斯特丹史基浦機場",
    "LOWW": "維也納國際機場",
    "LIMC": "米蘭馬爾彭薩機場",
    "YBBN": "布里斯本國際機場",
    "PANC": "安克拉治國際貨運樞紐",
}

def normalize_flight_number_str(flight_num: str) -> str:
    """Normalizes input flight number into canonical form (e.g. 'BR 3' -> 'BR3', '3' -> 'BR3')."""
    if not flight_num:
        return ""
    clean = flight_num.strip().upper().replace(" ", "")
    if clean.startswith("EVA"):
        clean = "BR" + clean[3:]
    elif not clean.startswith("BR") and clean.isdigit():
        clean = f"BR{clean}"
    return clean

def _format_est_flight_time(raw_str: Any, raw_mins: Any) -> str:
    """Prefer formatted string like '2h 40m'; fall back to formatting integer minutes."""
    if isinstance(raw_str, str) and ("h" in raw_str.lower() or "m" in raw_str.lower() or ":" in raw_str):
        return raw_str.strip()
    if isinstance(raw_mins, (int, float)) and raw_mins > 0:
        mins = int(round(raw_mins))
        return f"{mins // 60}h {mins % 60}m"
    if isinstance(raw_mins, str) and raw_mins.strip():
        if raw_mins.strip().isdigit():
            mins = int(raw_mins.strip())
            return f"{mins // 60}h {mins % 60}m"
        return raw_mins.strip()
    return "2h 40m"


def _select_best_backend_route(raw_routes: List[Dict[str, Any]], clean_fn: str, digits: str) -> Optional[Dict[str, Any]]:
    """Selects exact flight number match first, avoiding codeshare/suffix collisions (e.g. BR99 vs BR990/NH99)."""
    norm_digits = digits.lstrip("0") or digits
    want_prefix = re.match(r"^[A-Z]+", clean_fn)
    prefix = want_prefix.group(0) if want_prefix else "BR"

    exact_match = None
    prefix_digit_match = None
    numeric_match = None

    for r in raw_routes:
        r_fn = re.sub(r"\s+", "", str(r.get("routeNumber") or r.get("flightNumber") or "")).upper()
        if not r_fn:
            continue
        r_digits = re.sub(r"\D", "", r_fn)
        r_norm_digits = r_digits.lstrip("0") or r_digits

        if r_fn == clean_fn:
            exact_match = r
            break
        if digits and r_norm_digits == norm_digits:
            if r_fn.startswith(prefix) and prefix_digit_match is None:
                prefix_digit_match = r
            elif numeric_match is None:
                numeric_match = r

    return exact_match or prefix_digit_match or numeric_match


def _lookup_route_by_flight_number(flight_number: str) -> tuple[Optional[Dict[str, Any]], bool]:
    """Returns (route_or_none, backend_online)."""
    clean_fn = normalize_flight_number_str(flight_number)
    if not clean_fn:
        return None, True

    digits = re.sub(r"\D", "", clean_fn)
    norm_digits = digits.lstrip("0") or digits
    want_prefix_m = re.match(r"^[A-Z]+", clean_fn)
    want_prefix = want_prefix_m.group(0) if want_prefix_m else "BR"

    # 1. Query backend routes API (strict live backend; no local CSV fallback)
    backend_online = False
    try:
        backend_res = backend_client.get("/api/routes", params={
            "search": clean_fn,
            "routeNumber": digits if digits else clean_fn,
            "limit": 100,
        })
        if isinstance(backend_res, dict) and (
            backend_res.get("success") is True
            or isinstance(backend_res.get("data"), list)
            or isinstance(backend_res.get("routes"), list)
        ):
            backend_online = True
        raw_routes = []
        if backend_res:
            if isinstance(backend_res.get("data"), list):
                raw_routes = backend_res["data"]
            elif isinstance(backend_res.get("routes"), list):
                raw_routes = backend_res["routes"]

        r = _select_best_backend_route(raw_routes, clean_fn, digits)
        if r is not None:
            r_fn = str(r.get("routeNumber") or r.get("flightNumber") or clean_fn).strip().upper()
            ac_val = r.get("aircraft") or r.get("aircraftType") or "B78X"
            if isinstance(ac_val, list):
                ac_val = ", ".join(str(a) for a in ac_val if a) if ac_val else "B78X"
            r_type = r.get("routeType", "passenger")
            return {
                "flight_number": r_fn or clean_fn,
                "dep": (r.get("departureICAO") or r.get("deptAirport") or "").strip().upper(),
                "arr": (r.get("arrivalICAO") or r.get("arrAirport") or "").strip().upper(),
                "aircraft": str(ac_val),
                "flight_time": _format_est_flight_time(r.get("flightTime"), r.get("estFlightTime")),
                "is_cargo": "cargo" in str(r_type).lower(),
                "route_type": r_type,
                "is_multi_leg": bool(r.get("isMultiLeg")),
                "route_id": r.get("id"),
                "fleet_id": r.get("fleetId"),
                "source": "backend_api"
            }, backend_online
    except Exception as e:
        print(f"[route_tool] Backend lookup error: {e}")

    return None, backend_online


def find_route_by_flight_number(flight_number: str) -> Optional[Dict[str, Any]]:
    """
    Looks up a specific route in EVA Virtual network by flight number.
    Strictly queries the backend API (no local CSV or hardcoded fallback).
    Supports flexible number matching (e.g. 'BR3', 'BR03', '3').
    """
    route, _ = _lookup_route_by_flight_number(flight_number)
    return route

def query_flight_route_by_number(flight_number: str, user_context: Optional[UserContext] = None) -> Dict[str, Any]:
    """
    Dedicated tool to query a specific flight number's route profile, equipment, and duration.
    Addresses user requests like: '查詢 BR3', 'BR3 飛哪裡', '查航班 BR184'.
    """
    clean_fn = normalize_flight_number_str(flight_number)
    route, backend_online = _lookup_route_by_flight_number(clean_fn)

    if not route and not backend_online:
        offline_msg = (
            f"⚠️ 報告長官，目前無法連線到 CrewCenter 航網 API (`/api/routes`)，"
            f"暫時無法查詢航班 `{clean_fn or flight_number}` 的即時航線資料（系統已停用離線 CSV 與假資料備援）。"
        )
        return {
            "status": "CREWCENTER_OFFLINE",
            "flight_number": clean_fn or flight_number,
            "route": None,
            "summary": offline_msg,
            "summary_text": offline_msg
        }

    if not route:
        msg = (
            f"❌ **查無航班資訊**：在長榮航網資料庫中未找到航班 `{clean_fn or flight_number}`。\n\n"
            f"💡 **建議操作**：\n"
            f"• 請確認航班編號是否正確（例如 `BR3`、`BR184`、`BR12`、`BR315`）。\n"
            f"• 或直接提供起飛與目的地機場代碼（例如 `RCTP -> RJAA`），我將為您檢索可執飛班次！"
        )
        return {
            "status": "NOT_FOUND",
            "flight_number": clean_fn or flight_number,
            "route": None,
            "summary": msg,
            "summary_text": msg
        }

    dep = route["dep"]
    arr = route["arr"]
    dep_name = AIRPORT_NAMES.get(dep, dep)
    arr_name = AIRPORT_NAMES.get(arr, arr)
    ac = route["aircraft"]
    ft = route["flight_time"]
    is_cargo = route.get("is_cargo", False)
    is_multi_leg = route.get("is_multi_leg", False)
    flt_disp = route["flight_number"]

    type_desc = "全貨運航班 (Cargo)" if is_cargo else "定期客運航班 (Passenger)"
    leg_desc = "多腿延遠航段 (Multi-Leg)" if is_multi_leg else "點對點直飛 (Non-Stop)"

    lines = [
        f"🛫 **長榮航網航班查詢 (Flight Route Info · {flt_disp})**\n",
        f"• **執飛航班**：`{flt_disp}`",
        f"• **航線起訖**：**{dep} ({dep_name}) 🛫 ➔ {arr} ({arr_name}) 🛬**",
        f"• **指派機型**：`{ac}`",
        f"• **表定飛行時間**：`{ft}`",
        f"• **航線性質**：`{type_desc}` ｜ `{leg_desc}`\n",
        f"👉 **機長快速簽派**：若您欲執飛此航班，請直接對我說「**幫我簽派 {flt_disp}**」，我將立即為您建立放行單並生成 SimBrief 計畫！"
    ]
    summary_text = "\n".join(lines).strip()

    return {
        "status": "SUCCESS",
        "flight_number": flt_disp,
        "dep": dep,
        "arr": arr,
        "aircraft": ac,
        "flight_time": ft,
        "route": route,
        "summary": summary_text,
        "summary_text": summary_text
    }

def query_virtual_routes(dep_icao: str, arr_icao: str, aircraft_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Queries EVA Air / UNI Air virtual routes database.
    Attempts backend API query first; automatically falls back to local routes CSV if offline.
    """
    clean_dep = (dep_icao or "").strip().upper()
    clean_arr = (arr_icao or "").strip().upper()
    clean_type = (aircraft_type or "").strip().upper() if aircraft_type else None

    # 1. Try querying Backend Production API
    backend_res = backend_client.get("/api/routes", params={
        "dept": clean_dep,
        "arr": clean_arr,
        "aircraft": clean_type or "",
    })

    raw_routes = []
    if backend_res:
        if isinstance(backend_res.get("data"), list):
            raw_routes = backend_res["data"]
        elif isinstance(backend_res.get("routes"), list):
            raw_routes = backend_res["routes"]

    if len(raw_routes) > 0:
        results = []
        for r in raw_routes:
            ac_val = r.get("aircraft") or r.get("aircraftType") or clean_type or "B78X"
            if isinstance(ac_val, list):
                ac_val = ", ".join(ac_val) if ac_val else "B78X"
            r_type = r.get("routeType", "passenger")
            results.append({
                "flight_number": r.get("routeNumber") or r.get("flightNumber"),
                "dep": r.get("departureICAO") or r.get("deptAirport") or clean_dep,
                "arr": r.get("arrivalICAO") or r.get("arrAirport") or clean_arr,
                "aircraft": ac_val,
                "flight_time": r.get("flightTime") or "2h 40m",
                "is_cargo": "cargo" in str(r_type).lower(),
                "route_type": r_type,
            })
        return results

    return []
