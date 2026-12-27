"""
Live read-only contract & 26-sidebar-button test suite (zero mocks, zero fake fallbacks).

Run explicitly with:
    $env:RUN_LIVE_TESTS="1"; python -m unittest tests/test_live_contract.py -v

Notes:
- Hits real https://api.eva-virtual.com GET endpoints and the configured live LLM (llm_first).
- The 2 mutating dispatch buttons ('幫我簽派 BR3', '幫我簽派 BR184 飛往成田') intercept ONLY
  generate_dispatch() with a read-only spy so production Active Dispatch is never overwritten.
- Never prints or writes tokens/secrets.
"""

import os
import re
import time
import unittest
from unittest.mock import patch

from src.agent import BRVAAgent
from src.client import backend_client
from src.config import config
from src.context import UserContext
from src.memory import AgentMemory


LIVE_ENABLED = os.getenv("RUN_LIVE_TESTS") == "1"


# Exact prompts copied from src/ui/web.py sidebar buttons (26 static buttons; upload button requires a user file)
SIDEBAR_READONLY_CASES = [
    ("L538_br3_route", "查詢 BR3 航班航線與指派機型", ["query_flight_route_by_number"]),
    ("L541_rotw", "推薦本週 ROTW 每週精選航線", ["recommend_routes_and_codeshares", "query_events_and_rotw"]),
    (
        "L544_rctp_rjaa_wx_route",
        "我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)，請幫我檢查目的地天氣，推薦合適的班次，並告訴我降落時需要注意的風向風險。",
        ["fetch_aviation_weather", "query_virtual_routes"],
    ),
    ("L550_active_dispatch", "查詢我目前是否有生效中的簽派放行單 (Active Dispatch)？", ["query_active_dispatch"]),
    ("L553_rctp_05l_wx", "幫我查一下 RCTP 05L 即時天氣與側風", ["fetch_aviation_weather"]),
    ("L556_uni_air_routes", "請推薦我幾條適合執飛的 UNI Air (立榮航空) 航線", ["recommend_routes_and_codeshares"]),
    ("L560_sop_start_taxi", "請問 B777 與 A321 雙發噴射客機的地面發動機啟動順序與滑行速限是多少？", ["query_flight_sop_and_regulations"]),
    ("L563_exam_auto_fail", "請問術科實作考核中，哪些重大違規情事會直接觸發一票否決 (Automatic Fail)？及格門檻是多少？", ["query_flight_sop_and_regulations"]),
    ("L566_live_rules", "請問 LIVE 機隊每位機師最多可以預約幾架飛機？若發生墜機事故需要在多久內通報？", ["query_flight_sop_and_regulations"]),
    ("L569_telemetry_pass", "請幫我審核 sample_flight_pass.csv 飛行黑盒子紀錄。", ["analyze_flight_telemetry"]),
    ("L572_telemetry_fail", "請幫我審核 sample_flight_fail.csv 飛行黑盒子紀錄。", ["analyze_flight_telemetry"]),
    ("L618_pilot_profile", "幫我查我的點數與個人檔案", ["query_pilot_profile"]),
    ("L621_search_eva001", "搜尋飛官 EVA001 的資料與飛行檔案", ["search_pilot_user"]),
    ("L624_leaderboard_hours", "幫我查飛行員時數排行榜與名次", ["query_leaderboard"]),
    ("L627_inventory_readonly", "幫我看一下我的道具庫與持有的通行證", ["query_pilot_inventory"]),
    ("L630_calendar_and_rotw", "查詢近期官方活動與本週 ROTW", ["query_calendar_events", "query_events_and_rotw", "recommend_routes_and_codeshares"]),
    ("L633_pireps", "查看我最近的飛行紀錄與落地接地垂直速度", ["query_pilot_pireps"]),
    ("L636_gallery", "幫我看看藝廊目前有什麼精選照片", ["query_media_gallery"]),
    ("L639_store_readonly", "幫我看一下商城目前架上有什麼商品", ["query_store_catalog"]),
    ("L643_atc_rank", "查詢我的 ATC rank 與距離下一個等級還多久", ["query_atc_status"]),
    ("L646_atc_mentoring", "檢查我是否滿足 /atc/mentoring 的培訓條件？", ["query_atc_mentoring_eligibility"]),
    ("L649_live_overview", "查詢 /live/overview Live 模式機隊總覽與營運狀態", ["query_live_overview"]),
    ("L652_live_radar", "查詢目前有哪些長榮班機在線上飛行？", ["query_live_radar_and_tracker"]),
    ("L655_codeshare_partners", "長榮航空現在有幾個 codeshare 夥伴？名單有哪些航空公司？", ["query_codeshare_partners"]),
]

SIDEBAR_DISPATCH_DRYRUN_CASES = [
    ("L535_dispatch_br3", "幫我簽派 BR3", "BR3"),
    ("L547_dispatch_br184", "幫我簽派 BR184 飛往成田", "BR184"),
]

FORBIDDEN_OUTPUT_PATTERNS = [
    (r"<a?:\w+:\d+>", "raw Discord custom emoji"),
    (r"<@&?\d+>", "raw Discord mention"),
    (r"<span\b", "raw HTML span tag"),
    (r"跑道\s*AUTO\b", "unresolved AUTO runway"),
    (r"AttributeError|TypeError|KeyError|Traceback \(most recent call last\)", "Python exception leak"),
]

CALENDAR_FORBIDDEN_PATTERNS = [
    (r"1st Anniversary", "expired 2025 anniversary"),
    (r"2nd Anniversary", "expired 2026 anniversary"),
]

FORBIDDEN_STATUS_SUBSTRINGS = [
    "\"status\": \"ERROR\"",
    "\"status\": \"CREWCENTER_OFFLINE\"",
    "\"status\": \"UNAUTHENTICATED\"",
    "【LLM 執行異常】",
    "目前似乎無法連線到 CrewCenter",
    "無法取得即時 METAR",
]


@unittest.skipUnless(LIVE_ENABLED, "Set RUN_LIVE_TESTS=1 to run live no-fallback contract tests.")
class TestLiveBackendContracts(unittest.TestCase):
    """Suite A: Real read-only GET contract checks against https://api.eva-virtual.com."""

    @classmethod
    def setUpClass(cls):
        cls.token = (config.OFFICIAL_TEST_TOKEN or "").strip()
        if not cls.token:
            raise RuntimeError("OFFICIAL_TEST_TOKEN is required for live contract tests.")
        val = backend_client.verify_token(cls.token)
        if not val or not val.get("valid"):
            raise RuntimeError(f"OFFICIAL_TEST_TOKEN invalid or backend unreachable: {val}")
        cls.user = UserContext(
            is_authenticated=True,
            user_id=str(val["user"].get("userId")),
            callsign=val["user"].get("callsign", "PILOT"),
            username=val["user"].get("username", "Pilot"),
            delegation_token=cls.token,
            scopes=val["user"].get("scopes") or [],
        )

    def _get(self, path, params=None):
        res = backend_client.get(path, params=params, user_token=self.token)
        self.assertIsInstance(res, dict, f"{path} returned non-dict: {type(res)}")
        code = res.get("_status_code")
        self.assertFalse(isinstance(code, int) and code >= 400, f"{path} returned HTTP {code}")
        return res

    def test_metar_contract(self):
        res = self._get("/api/weather/metar", {"airport": "RCTP", "icao": "RCTP"})
        self.assertTrue(res.get("success"))
        metar = res.get("metar")
        raw = metar.get("raw") if isinstance(metar, dict) else metar
        self.assertIsInstance(raw, str)
        self.assertIn("RCTP", raw)

    def test_routes_and_airlines_contract(self):
        airlines = self._get("/api/airlines", {"includeNonCodeshare": "false"})
        data = airlines.get("data") or airlines.get("airlines")
        self.assertIsInstance(data, list)
        self.assertGreater(len(data), 0)
        self.assertIn("_count", data[0])

        routes = self._get("/api/routes", {"airlineId": "105", "limit": 5})
        r_list = routes.get("data") or routes.get("routes")
        self.assertIsInstance(r_list, list)
        self.assertGreater(len(r_list), 0)
        self.assertIn("departureICAO", r_list[0])
        self.assertIn("arrivalICAO", r_list[0])

    def test_dispatch_active_vs_users_me_contract(self):
        me = self._get("/api/users/me")
        self.assertTrue(me.get("success"))
        me_data = me.get("data") or {}
        self.assertIn("points", me_data)
        self.assertIn("totalFlightTime", me_data)
        # Document real contract: /api/users/me does NOT return activeDispatch
        self.assertNotIn("activeDispatch", me_data)

        active = self._get("/api/dispatch/active")
        self.assertIn("activeDispatch", active)
        disp = active["activeDispatch"]
        if disp is not None:
            self.assertIn("departureICAO", disp)
            self.assertIn("arrivalICAO", disp)
            self.assertIn("aircraft", disp)
            self.assertIn("status", disp)

    def test_calendar_events_contract(self):
        res = self._get("/api/calendar/events", {"limit": 20, "includeRotw": "true"})
        self.assertTrue(res.get("success"))
        events = res.get("data") or []
        self.assertIsInstance(events, list)
        if events:
            self.assertIn("title", events[0])
            self.assertIn("startTime", events[0])
            self.assertIn("endTime", events[0])
            self.assertIn("metadata", events[0])

    def test_leaderboard_pireps_media_store_atc_live_contracts(self):
        lb = self._get("/api/leaderboard", {"category": "pilot", "sortBy": "totalFlightTime", "days": "30"})
        self.assertTrue(lb.get("success"))
        self.assertIsInstance(lb.get("data"), list)

        pireps = self._get("/api/pireps", {"limit": 5})
        self.assertTrue(pireps.get("success") or isinstance(pireps.get("data"), list))

        media = self._get("/api/media", {"limit": 5, "featured": "true"})
        self.assertIsInstance(media, dict)

        store = self._get("/api/store/items")
        self.assertIsInstance(store, dict)

        atc_stats = self._get("/api/atc/stats")
        self.assertIsInstance(atc_stats, dict)

        prereq = self._get("/api/atc/mentoring/prerequisites")
        self.assertIsInstance(prereq, dict)

        fleets = self._get("/api/fleets/live")
        self.assertIsInstance(fleets, dict)

        flights = self._get("/api/flights/live")
        self.assertIsInstance(flights, dict)

        users = self._get("/api/users", {"search": "EVA001", "limit": 10})
        self.assertIsInstance(users, dict)


@unittest.skipUnless(LIVE_ENABLED, "Set RUN_LIVE_TESTS=1 to run live sidebar button tests.")
class TestLiveSidebarButtonsLLMFirst(unittest.TestCase):
    """Suite B: Executes all 26 static sidebar prompts in web.py with real llm_first + real backend."""

    @classmethod
    def setUpClass(cls):
        cls.token = (config.OFFICIAL_TEST_TOKEN or "").strip()
        if not cls.token:
            raise RuntimeError("OFFICIAL_TEST_TOKEN is required for live sidebar tests.")
        val = backend_client.verify_token(cls.token)
        if not val or not val.get("valid"):
            raise RuntimeError(f"OFFICIAL_TEST_TOKEN invalid: {val}")
        cls.user = UserContext(
            is_authenticated=True,
            user_id=str(val["user"].get("userId")),
            callsign=val["user"].get("callsign", "PILOT"),
            username=val["user"].get("username", "Pilot"),
            rank_name=val["user"].get("rankName", "Pilot"),
            points=float(val["user"].get("points") or 0),
            flight_time_hours=float(val["user"].get("flightTimeHours") or 0),
            delegation_token=cls.token,
            scopes=val["user"].get("scopes") or [],
        )

    def _assert_clean_response(self, resp: str, case_id: str):
        self.assertTrue(bool((resp or "").strip()), f"[{case_id}] empty response")
        for pat, label in FORBIDDEN_OUTPUT_PATTERNS:
            self.assertIsNone(re.search(pat, resp), f"[{case_id}] found {label}: {resp[:300]}")
        if "rotw" in case_id or "calendar" in case_id:
            for pat, label in CALENDAR_FORBIDDEN_PATTERNS:
                self.assertIsNone(re.search(pat, resp), f"[{case_id}] found {label}: {resp[:300]}")
        for bad in FORBIDDEN_STATUS_SUBSTRINGS:
            self.assertNotIn(bad, resp, f"[{case_id}] found failure indicator {bad!r}: {resp[:300]}")

    def test_all_24_readonly_sidebar_prompts(self):
        failures = []
        pace_s = float(os.getenv("LIVE_LLM_PACE_SECONDS", "4.5"))
        for idx, (case_id, prompt, expected_tools) in enumerate(SIDEBAR_READONLY_CASES):
            if idx > 0 and pace_s > 0:
                time.sleep(pace_s)
            agent = BRVAAgent(memory=AgentMemory(), routing_mode="llm_first")
            if getattr(agent.llm, "provider_name", "offline") == "offline":
                self.fail("No live LLM provider configured for llm_first sidebar verification.")
            try:
                resp, trace = agent.run(prompt, user_context=self.user, verbose=False, return_trace=True)
                called_tools = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
                metrics = agent.last_metrics or {}
                print(
                    f"[SIDEBAR] {case_id} | mode={metrics.get('planning_mode')} "
                    f"| llm={metrics.get('llm_calls')} | tools={called_tools} "
                    f"| {metrics.get('elapsed_ms', 0):.0f}ms"
                )
                # Ensure LLM actually planned (not silent fallback from 429)
                if metrics.get("planning_mode") != "llm_first":
                    failures.append(f"{case_id}: expected planning_mode=llm_first, got {metrics.get('planning_mode')}")
                    continue
                # Ensure at least one expected tool ran
                if not any(t in called_tools for t in expected_tools):
                    failures.append(f"{case_id}: expected one of {expected_tools}, got {called_tools}")
                    continue
                # Ensure tool did not end in ERROR / CREWCENTER_OFFLINE / UNAUTHENTICATED
                obs_errors = [
                    s for s in trace
                    if s.get("type") == "observation"
                    and isinstance(s.get("result"), dict)
                    and str(s["result"].get("status", "")).upper() in ("ERROR", "CREWCENTER_OFFLINE", "UNAUTHENTICATED")
                ]
                if obs_errors:
                    failures.append(f"{case_id}: tool error observation: {obs_errors[0].get('result')}")
                    continue
                self._assert_clean_response(resp, case_id)
            except BaseException as exc:
                failures.append(f"{case_id}: {exc}")

        if failures:
            self.fail("Sidebar read-only failures:\n- " + "\n- ".join(failures))

    def test_2_dispatch_sidebar_prompts_dryrun(self):
        """Intercepts ONLY generate_dispatch so production activeDispatch is never mutated."""
        failures = []
        pace_s = float(os.getenv("LIVE_LLM_PACE_SECONDS", "4.5"))
        for idx, (case_id, prompt, expected_flt) in enumerate(SIDEBAR_DISPATCH_DRYRUN_CASES):
            if idx > 0 and pace_s > 0:
                time.sleep(pace_s)
            captured = []

            def dry_run_dispatch(flight_number, aircraft_type=None, dep_icao=None, arr_icao=None, user_context=None, **kw):
                captured.append({
                    "flight_number": flight_number,
                    "aircraft_type": aircraft_type,
                    "dep_icao": dep_icao,
                    "arr_icao": arr_icao,
                })
                return {
                    "status": "DRY_RUN_OK",
                    "flight_number": flight_number,
                    "dep_icao": dep_icao,
                    "arr_icao": arr_icao,
                    "aircraft_type": aircraft_type,
                    "summary": f"[DRY RUN] {flight_number} ({dep_icao} -> {arr_icao}, {aircraft_type}) 驗證通過（未寫入生產環境）。",
                }

            agent = BRVAAgent(memory=AgentMemory(), routing_mode="llm_first")
            from src.tools import TOOL_REGISTRY
            patched_reg = dict(TOOL_REGISTRY)
            patched_reg["generate_dispatch"] = dry_run_dispatch
            patched_reg["generate_simbrief_dispatch"] = dry_run_dispatch
            try:
                with patch("src.agent.TOOL_REGISTRY", patched_reg):
                    resp, trace = agent.run(prompt, user_context=self.user, verbose=False, return_trace=True)
                called_tools = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
                print(f"[SIDEBAR DRY-RUN] {case_id} | tools={called_tools} | captured={captured}")
                if not captured:
                    failures.append(f"{case_id}: generate_dispatch not invoked (tools={called_tools}, resp={resp[:160]})")
                    continue
                if captured[0]["flight_number"] != expected_flt:
                    failures.append(f"{case_id}: expected {expected_flt}, got {captured[0]}")
                    continue
                for k in ("dep_icao", "arr_icao"):
                    v = str(captured[0].get(k) or "")
                    if not re.fullmatch(r"[A-Z]{4}", v):
                        failures.append(f"{case_id}: invalid {k} leaked to generate_dispatch: {captured[0]}")
                        break
                ac = str(captured[0].get("aircraft_type") or "")
                if not ac or ac.startswith("_") or ac == "AUTO":
                    failures.append(f"{case_id}: placeholder aircraft_type leaked to generate_dispatch: {captured[0]}")
                    continue
            except BaseException as exc:
                failures.append(f"{case_id}: {exc}")

        if failures:
            self.fail("Sidebar dispatch dry-run failures:\n- " + "\n- ".join(failures))

    def test_negative_missing_flight_never_guesses_rctp(self):
        time.sleep(float(os.getenv("LIVE_LLM_PACE_SECONDS", "4.5")))
        agent = BRVAAgent(memory=AgentMemory(), routing_mode="llm_first")
        resp, trace = agent.run("幫我查一下 MN926", user_context=self.user, verbose=False, return_trace=True)
        wx_calls = [s for s in trace if s.get("type") == "tool_call" and s.get("tool") == "fetch_aviation_weather"]
        self.assertEqual(wx_calls, [], f"MN926 lookup must not call fetch_aviation_weather: {wx_calls}")
        self.assertNotIn("METAR RCTP", resp)


if __name__ == "__main__":
    unittest.main()
