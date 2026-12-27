"""
Shared HTTP-layer mock stubs strictly for unit tests and offline evaluation harnesses.
Never imported by production code under src/.
"""
from typing import Any, Dict, Optional

MOCK_AIRLINES = [
    {"id": 90, "name": "EVA Air", "code": "BR", "alliance": "Star Alliance", "isCodeshare": False, "isMain": True, "status": "active", "_count": {"routes": 120}, "routeAircraftMappings": [1, 2]},
    {"id": 101, "name": "全日空 (All Nippon Airways)", "code": "NH", "alliance": "Star Alliance", "isCodeshare": True, "isMain": False, "status": "active", "_count": {"routes": 18}, "routeAircraftMappings": [1, 2]},
    {"id": 102, "name": "新加坡航空 (Singapore Airlines)", "code": "SQ", "alliance": "Star Alliance", "isCodeshare": True, "isMain": False, "status": "active", "_count": {"routes": 14}, "routeAircraftMappings": [1]},
    {"id": 103, "name": "聯合航空 (United Airlines)", "code": "UA", "alliance": "Star Alliance", "isCodeshare": True, "isMain": False, "status": "active", "_count": {"routes": 16}, "routeAircraftMappings": [1, 2]},
    {"id": 104, "name": "韓亞航空 (Asiana Airlines)", "code": "OZ", "alliance": "Star Alliance", "isCodeshare": True, "isMain": False, "status": "active", "_count": {"routes": 10}, "routeAircraftMappings": [1]},
    {"id": 105, "name": "土耳其航空 (Turkish Airlines)", "code": "TK", "alliance": "Star Alliance", "isCodeshare": True, "isMain": False, "status": "active", "_count": {"routes": 8}, "routeAircraftMappings": [1]},
]

MOCK_ROUTES = [
    {
        "id": "r-br3",
        "airlineId": 90,
        "routeNumber": "BR3",
        "departureICAO": "KIAD",
        "arrivalICAO": "RCTP",
        "originCity": "Washington Dulles",
        "destinationCity": "Taipei Taoyuan",
        "aircraft": ["B789"],
        "flightTime": "15h 0m",
        "estFlightTime": 900,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "長榮航空 (EVA Air)", "isMain": True, "isCodeshare": False},
    },
    {
        "id": "r-br4",
        "airlineId": 90,
        "routeNumber": "BR4",
        "departureICAO": "RCTP",
        "arrivalICAO": "KIAD",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Washington Dulles",
        "aircraft": ["B789"],
        "flightTime": "14h 0m",
        "estFlightTime": 840,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "長榮航空 (EVA Air)", "isMain": True, "isCodeshare": False},
    },
    {
        "id": "r-br184",
        "airlineId": 90,
        "routeNumber": "BR184",
        "departureICAO": "RCTP",
        "arrivalICAO": "RJAA",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Tokyo Narita",
        "aircraft": ["B78X"],
        "flightTime": "2h 40m",
        "estFlightTime": 160,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "長榮航空 (EVA Air)", "isMain": True, "isCodeshare": False},
    },
    {
        "id": "r-br198",
        "airlineId": 90,
        "routeNumber": "BR198",
        "departureICAO": "RCTP",
        "arrivalICAO": "RJAA",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Tokyo Narita",
        "aircraft": ["B78X"],
        "flightTime": "2h 45m",
        "estFlightTime": 165,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "長榮航空 (EVA Air)", "isMain": True, "isCodeshare": False},
    },
    {
        "id": "r-br12",
        "airlineId": 103,
        "routeNumber": "BR12 / UA6772",
        "departureICAO": "RCTP",
        "arrivalICAO": "KLAX",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Los Angeles",
        "aircraft": ["B77W"],
        "flightTime": "11h 0m",
        "estFlightTime": 660,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 103, "name": "聯合航空 (United Airlines)", "isMain": False, "isCodeshare": True},
    },
    {
        "id": "r-br130",
        "airlineId": 101,
        "routeNumber": "BR130 / NH5830",
        "departureICAO": "RCTP",
        "arrivalICAO": "RJBB",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Osaka Kansai",
        "aircraft": ["B78X"],
        "flightTime": "2h 0m",
        "estFlightTime": 120,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 101, "name": "全日空 (All Nippon Airways)", "isMain": False, "isCodeshare": True},
    },
    {
        "id": "r-br315",
        "airlineId": 90,
        "routeNumber": "BR315",
        "departureICAO": "RCTP",
        "arrivalICAO": "YBBN",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Brisbane",
        "aircraft": ["B78X"],
        "flightTime": "8h 30m",
        "estFlightTime": 510,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "長榮航空 (EVA Air)", "isMain": True, "isCodeshare": False},
    },
    {
        "id": "r-br395",
        "airlineId": 90,
        "routeNumber": "BR395",
        "departureICAO": "RCTP",
        "arrivalICAO": "VVTS",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Ho Chi Minh City",
        "aircraft": ["A321"],
        "flightTime": "3h 25m",
        "estFlightTime": 205,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "長榮航空 (EVA Air)", "isMain": True, "isCodeshare": False},
    },
    {
        "id": "r-b7-8601",
        "airlineId": 90,
        "routeNumber": "B78601",
        "departureICAO": "RCSS",
        "arrivalICAO": "RCKH",
        "originCity": "Taipei Songshan",
        "destinationCity": "Kaohsiung",
        "aircraft": ["A321"],
        "flightTime": "0h 55m",
        "estFlightTime": 55,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "立榮航空 (UNI Air)", "isMain": True, "isCodeshare": False},
    },
    {
        "id": "r-br184-nh",
        "airlineId": 101,
        "routeNumber": "BR184 / NH5824",
        "departureICAO": "RCTP",
        "arrivalICAO": "RJAA",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Tokyo Narita",
        "aircraft": ["B78X"],
        "flightTime": "2h 40m",
        "estFlightTime": 160,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 101, "name": "全日空 (All Nippon Airways)", "isMain": False, "isCodeshare": True},
    },
    {
        "id": "r-br95",
        "airlineId": 90,
        "routeNumber": "BR95",
        "departureICAO": "RCTP",
        "arrivalICAO": "LIMC",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Milan Malpensa",
        "aircraft": "B789/B78X",
        "flightTime": "14h 10m",
        "estFlightTime": 850,
        "routeType": "passenger",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "長榮航空 (EVA Air)", "isMain": True, "isCodeshare": False},
    },
    {
        "id": "r-br618",
        "airlineId": 90,
        "routeNumber": "BR618",
        "departureICAO": "RCTP",
        "arrivalICAO": "PANC",
        "originCity": "Taipei Taoyuan",
        "destinationCity": "Anchorage",
        "aircraft": ["B77F"],
        "flightTime": "8h 30m",
        "estFlightTime": 510,
        "routeType": "cargo",
        "isMultiLeg": False,
        "airline": {"id": 90, "name": "長榮航空 (EVA Air)", "isMain": True, "isCodeshare": False},
    },
]

MOCK_METARS = {
    "RCTP": "RCTP 210800Z 06018G28KT 9999 FEW020 BKN040 24/18 Q1016 NOSIG",
    "RJAA": "RJAA 210800Z 20015G25KT 9999 FEW030 22/16 Q1008 NOSIG",
    "RJBB": "RJBB 210800Z 23010KT 9999 SKC 20/14 Q1012 NOSIG",
    "VHHH": "VHHH 210800Z 08014KT 9999 FEW025 26/20 Q1014 NOSIG",
    "RCKH": "RCKH 210800Z 34008KT 9999 SCT025 28/22 Q1012 NOSIG",
    "RCSS": "RCSS 210800Z 09012KT 9999 FEW030 22/15 Q1013",
    "KIAD": "KIAD 210800Z 27012KT 9999 FEW040 16/09 Q1015 NOSIG",
    "KSFO": "KSFO 210800Z 29014KT 9999 FEW025 18/11 Q1016 NOSIG",
    "LOWW": "LOWW 210800Z 30016KT 9999 SCT035 12/06 Q1018 NOSIG",
}


def fake_backend_get(endpoint: str, params: Optional[Dict[str, Any]] = None, user_token: Optional[str] = None, timeout: Optional[float] = None):
    p = params or {}
    if endpoint == "/api/weather/metar":
        icao = str(p.get("icao") or p.get("airport") or "").strip().upper()
        raw = MOCK_METARS.get(icao, f"{icao} 210800Z 09012KT 9999 FEW030 22/15 Q1013")
        return {"success": True, "metar": {"raw": raw}}

    if endpoint == "/api/routes":
        dept = str(p.get("dept") or "").strip().upper()
        arr = str(p.get("arr") or "").strip().upper()
        ac = str(p.get("aircraft") or "").strip().upper()
        search = str(p.get("search") or "").strip().upper()
        airline = str(p.get("airline") or "").strip().lower()
        airline_id = str(p.get("airlineId") or "").strip()
        flown_status = str(p.get("flownStatus") or "").strip().lower()
        durations = str(p.get("durations") or "").strip().lower()
        rows = list(MOCK_ROUTES)
        if dept:
            rows = [r for r in rows if r["departureICAO"] == dept]
        if arr:
            rows = [r for r in rows if r["arrivalICAO"] == arr]
        if ac:
            def _ac_match(item_ac):
                if isinstance(item_ac, list):
                    return any(ac in str(a).upper() or str(a).upper() in ac for a in item_ac)
                return ac in str(item_ac).upper()
            rows = [r for r in rows if _ac_match(r["aircraft"])]
        if search:
            rows = [r for r in rows if search in r["routeNumber"].upper() or r["routeNumber"].upper().startswith(search)]
        # Match real brva_backend behavior: ?airline= only recognizes eva/uni/main/our/all
        if airline and airline != "all":
            tokens = [t.strip() for t in airline.split(",")]
            if "main" in tokens or "our" in tokens:
                rows = [r for r in rows if r["airline"].get("isMain")]
            elif "eva" in tokens:
                rows = [r for r in rows if r["airline"].get("isMain") and "UNI" not in r["airline"].get("name", "")]
            elif "uni" in tokens:
                rows = [r for r in rows if "UNI" in r["airline"].get("name", "")]
        if airline_id:
            wanted_ids = {x.strip() for x in airline_id.split(",") if x.strip()}
            rows = [r for r in rows if str(r.get("airlineId")) in wanted_ids]
        if flown_status == "cargo":
            rows = [r for r in rows if str(r.get("routeType") or "").lower() == "cargo"]
        if durations:
            d_tokens = {x.strip() for x in durations.split(",") if x.strip()}
            def _dur_match(est):
                return (
                    ("lt2" in d_tokens and est < 120)
                    or ("2to5" in d_tokens and 120 <= est <= 300)
                    or ("5to10" in d_tokens and 300 < est <= 600)
                    or ("gt10" in d_tokens and est > 600)
                )
            rows = [r for r in rows if _dur_match(r.get("estFlightTime", 0))]
        return {"success": True, "data": rows}

    if endpoint == "/api/users/me":
        return {
            "success": True,
            "data": {
                "userId": "user_eva_888",
                "callsign": "EVA001",
                "username": "Captain Chen",
                "rank": {"name": "Senior Captain", "level": 6},
                "points": 2500,
                "totalFlightTime": 28830,
                "currentLocation": "TPE Hub (RCTP)",
                "hasSimbrief": False,
                "hasInfiniteFlight": True,
            },
        }

    if endpoint == "/api/users":
        kw = str(p.get("search") or "").strip().upper()
        pool = [
            {
                "id": "1",
                "callsign": "EVA001",
                "username": "EVA Senior Captain",
                "ifcName": "EVA001_Official",
                "rank": {"name": "Senior Captain", "level": 6},
                "atcRank": {"name": "認證航管員", "level": 2},
                "flightTime": 28830,
                "points": 2500,
                "approvedPireps": 128,
                "status": "active",
            },
            {
                "id": "510672556454576139",
                "callsign": "EVA495BR",
                "username": "EVA Pilot 495",
                "ifcName": "EVA495BR",
                "rank": {"name": "Captain", "level": 5},
                "atcRank": {"name": "認證航管員", "level": 2},
                "flightTime": 15420,
                "points": 1850,
                "approvedPireps": 64,
                "status": "active",
            },
        ]
        hits = [u for u in pool if kw in u["callsign"].upper() or kw in u["username"].upper()]
        return {"success": True, "data": {"users": hits}}

    if endpoint == "/api/store/items":
        return {
            "success": True,
            "items": [
                {"id": "i1", "name": "長程航線特許卡 (Long-Haul Charter)", "effectivePrice": 1200, "category": "charter", "description": "跨洋長程自由包機許可"},
                {"id": "i2", "name": "全球自由包機特許卡 (Charter Ticket)", "effectivePrice": 500, "category": "charter", "description": "全球不定期包機任務"},
                {"id": "i3", "name": "週末雙倍積分卡 (Weekend Booster)", "effectivePrice": 600, "category": "item", "description": "週末飛行 2x 積分"},
            ],
        }

    if endpoint == "/api/calendar/events":
        return {
            "success": True,
            "data": [
                {
                    "id": "ev-rotw-1",
                    "title": "ROTW 本週精選：BR3 / BR315 / BR184 雙倍哩程活動",
                    "description": "執飛本週 ROTW 指定航線 BR3、BR315、BR184 享有 2.0x 雙倍哩程與積分加成！",
                    "startTime": "2026-12-20T00:00:00Z",
                    "endTime": "2026-12-27T23:59:59Z",
                    "authorName": "EVA Operations",
                    "metadata": {"isROTW": True},
                },
            ],
        }

    if endpoint == "/api/atc/stats":
        return {
            "success": True,
            "data": {
                "currentRank": {"name": "認證航管員", "level": 2},
                "nextRank": {"name": "資深航管員", "level": 3, "minDutyHours": 15.0, "minOperations": 350, "minTowerHours": 10.0},
                "totalAtcDutyMinutes": 510,
                "atcOperations": 185,
                "towerAtcMinutes": 300,
                "groundAtcMinutes": 150,
                "radarAtcMinutes": 60,
                "progress": 0.528,
            },
        }

    if endpoint == "/api/atc/mentoring/prerequisites":
        return {
            "success": True,
            "data": {
                "role": "visitor",
                "canApply": False,
                "isMentoringOpen": True,
                "mentoringPausedReason": None,
                "isAlreadyEnrolled": False,
                "criteria": [
                    {"id": "silver_card", "title": "BRVA Silver Card Tier", "requirement": "Silver Card (銀卡) 以上", "passed": True, "currentValue": "Senior Captain (Level 6)"},
                    {"id": "atc_rep_duty_1h", "title": "ATC REP Duty Experience (1 Hour+)", "requirement": ">= 60 分鐘", "passed": True, "currentValue": "8.5h / 1.0h"},
                    {"id": "atc_rep_ops_50", "title": "ATC REP Operations (50+ Ops)", "requirement": ">= 50 Ops", "passed": True, "currentValue": "185 / 50 Ops"},
                    {"id": "points_3000", "title": "Training Tuition (3,000 Pts)", "requirement": "3,000 Pts", "passed": False, "currentValue": "2,500 / 3,000 Pts"},
                    {"id": "linked_if", "title": "Infinite Flight Account Linking", "requirement": "已連結 IF", "passed": True, "currentValue": "Connected"},
                ],
            },
        }

    if endpoint == "/api/fleets/live":
        return {
            "success": True,
            "summary": {"total": 25, "inFlight": 2, "onGround": 21, "maintenance": 2},
            "fleet": [
                {
                    "registration": "B-16701",
                    "aircraftType": "B777-300ER",
                    "flightNumber": "BR012",
                    "pilotName": "Captain Lin",
                    "originIcao": "RCTP",
                    "destinationIcao": "KLAX",
                    "status": "In Flight",
                    "altitude": 35000,
                    "speed": 485,
                    "progressPercent": 64,
                    "eteFormatted": "05h 12m",
                },
                {
                    "registration": "B-17801",
                    "aircraftType": "B787-10",
                    "flightNumber": "BR184",
                    "pilotName": "Captain Chen",
                    "originIcao": "RCTP",
                    "destinationIcao": "RJAA",
                    "status": "In Flight",
                    "altitude": 37000,
                    "speed": 510,
                    "progressPercent": 78,
                    "eteFormatted": "00h 35m",
                },
            ],
        }

    if endpoint == "/api/airlines":
        return {"success": True, "data": list(MOCK_AIRLINES)}

    return None
