import unittest
from unittest.mock import patch, MagicMock
from tests.mock_backend import fake_backend_get
from src.agent import AeroAgent
from src.memory import AgentMemory
from src.context import UserContext
from src.llm import OfflineRuleProvider
from src.tools.user_profile_tool import search_pilot_user
from src.tools.crewcenter_atc_tool import query_atc_status, query_atc_mentoring_eligibility
from src.tools.crewcenter_live_tool import query_live_overview
from src.tools.crewcenter_codeshare_tool import query_codeshare_partners, recommend_routes_and_codeshares

class TestCrewCenterExtendedTools(unittest.TestCase):
    def setUp(self):
        self.memory = AgentMemory()
        self.agent = AeroAgent(memory=self.memory, llm_provider=OfflineRuleProvider())
        self.auth_user = UserContext(
            is_authenticated=True,
            user_id="user_eva_888",
            callsign="EVA001",
            rank_name="Senior Captain",
            points=2500,
            delegation_token="valid_delegation_jwt"
        )
        self._get_patcher = patch("src.client.backend_client.get", side_effect=fake_backend_get)
        self._get_patcher.start()
        self.addCleanup(self._get_patcher.stop)

    def test_search_pilot_user(self):
        # 1. Search existing callsign
        res1 = search_pilot_user("EVA001", user_context=self.auth_user)
        self.assertEqual(res1["status"], "SUCCESS")
        self.assertTrue(res1["count"] >= 1)
        self.assertIn("EVA001", res1["summary"])
        self.assertIn("Senior Captain", res1["summary"])

        # 2. Search pilot 495
        res2 = search_pilot_user("EVA495BR", user_context=self.auth_user)
        self.assertEqual(res2["status"], "SUCCESS")
        self.assertIn("EVA495BR", res2["summary"])

        # 3. Empty keyword
        res3 = search_pilot_user("", user_context=self.auth_user)
        self.assertEqual(res3["status"], "INVALID_KEYWORD")

    def test_query_atc_status(self):
        res = query_atc_status(user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertIn("認證航管員", res["current_rank"])
        self.assertIn("資深航管員", res["next_rank"])
        self.assertTrue(res["progress_percent"] > 0)
        self.assertTrue(res["duty_hours_remaining"] >= 0)
        self.assertTrue(res["operations_remaining"] >= 0)
        self.assertIn("長榮航管中心", res["summary"])
        self.assertIn("晉升達成進度", res["summary"])

    def test_query_atc_mentoring_eligibility(self):
        res = query_atc_mentoring_eligibility(user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertIn("criteria", res)
        self.assertEqual(len(res["criteria"]), 5) # 5 Verified Criteria
        self.assertIn("/atc/mentoring", res["summary"])
        self.assertIn("5 大考核條件檢驗", res["summary"])

    def test_query_live_overview(self):
        res = query_live_overview(user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertTrue(res["total_fleet"] > 0)
        self.assertTrue(res["in_flight_count"] >= 0)
        self.assertIn("/live/overview", res["summary"])
        self.assertIn("在空巡航執飛", res["summary"])

    def test_query_codeshare_partners(self):
        res = query_codeshare_partners(user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertTrue(res["total_codeshare_partners"] >= 5)
        self.assertIn("全日空", res["summary"])
        self.assertIn("聯合航空", res["summary"])
        self.assertIn("新加坡航空", res["summary"])

    def test_recommend_routes_and_codeshares(self):
        # 1. Recommend codeshare
        res1 = recommend_routes_and_codeshares(category="codeshare", user_context=self.auth_user)
        self.assertEqual(res1["status"], "SUCCESS")
        self.assertTrue(res1["recommended_count"] >= 1)
        self.assertIn("codeshare", res1["summary"].lower())

        # 2. Filter by ANA
        res2 = recommend_routes_and_codeshares(airline="ANA", user_context=self.auth_user)
        self.assertEqual(res2["status"], "SUCCESS")
        self.assertIn("NH", res2["summary"])

    def test_strict_no_fake_fallback_when_backend_offline(self):
        """When backend is unreachable, live tools MUST honestly report CREWCENTER_OFFLINE (no fake SUCCESS)."""
        with patch("src.client.backend_client.get", return_value=None):
            self.assertEqual(search_pilot_user("EVA001", user_context=self.auth_user)["status"], "CREWCENTER_OFFLINE")
            self.assertEqual(query_atc_status(user_context=self.auth_user)["status"], "CREWCENTER_OFFLINE")
            self.assertEqual(query_atc_mentoring_eligibility(user_context=self.auth_user)["status"], "CREWCENTER_OFFLINE")
            self.assertEqual(query_live_overview(user_context=self.auth_user)["status"], "CREWCENTER_OFFLINE")
            self.assertEqual(query_codeshare_partners(user_context=self.auth_user)["status"], "CREWCENTER_OFFLINE")
            self.assertEqual(recommend_routes_and_codeshares(category="rotw", user_context=self.auth_user)["status"], "CREWCENTER_OFFLINE")
            self.assertEqual(recommend_routes_and_codeshares(category="codeshare", user_context=self.auth_user)["status"], "CREWCENTER_OFFLINE")

    def test_mentoring_returns_role_from_prerequisites_without_calling_state(self):
        """Ensures query_atc_mentoring_eligibility never hits /api/atc/mentoring/state (401 on delegation)."""
        called_endpoints = []
        def _spy(endpoint, params=None, user_token=None, timeout=None):
            called_endpoints.append(endpoint)
            return fake_backend_get(endpoint, params=params, user_token=user_token, timeout=timeout)
        with patch("src.client.backend_client.get", side_effect=_spy):
            res = query_atc_mentoring_eligibility(user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertEqual(res["role"], "visitor")
        self.assertIn("/api/atc/mentoring/prerequisites", called_endpoints)
        self.assertNotIn("/api/atc/mentoring/state", called_endpoints)

    def test_codeshare_partners_uses_real_route_count(self):
        res = query_codeshare_partners(user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        nh = next(p for p in res["partners"] if p["code"] == "NH")
        self.assertEqual(nh["routes_count"], 18)

    def test_recommend_codeshare_uses_airline_id_param_not_airline_name(self):
        calls = []
        def _spy(endpoint, params=None, user_token=None, timeout=None):
            calls.append((endpoint, dict(params or {})))
            return fake_backend_get(endpoint, params=params, user_token=user_token, timeout=timeout)
        with patch("src.client.backend_client.get", side_effect=_spy):
            res = recommend_routes_and_codeshares(category="codeshare", user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        route_calls = [p for ep, p in calls if ep == "/api/routes"]
        self.assertEqual(len(route_calls), 1)
        self.assertIn("airlineId", route_calls[0])
        self.assertNotIn("airline", route_calls[0])
        self.assertNotIn("90", route_calls[0]["airlineId"].split(","))

    def test_recommend_ana_resolves_airline_id_and_returns_nh_routes(self):
        calls = []
        def _spy(endpoint, params=None, user_token=None, timeout=None):
            calls.append((endpoint, dict(params or {})))
            return fake_backend_get(endpoint, params=params, user_token=user_token, timeout=timeout)
        with patch("src.client.backend_client.get", side_effect=_spy):
            res = recommend_routes_and_codeshares(airline="ANA", user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertIn("NH", res["summary"])
        route_calls = [p for ep, p in calls if ep == "/api/routes"]
        self.assertEqual(route_calls[0]["airlineId"], "101")
        self.assertNotIn("airline", route_calls[0])

    def test_recommend_cargo_passes_flown_status_cargo(self):
        calls = []
        def _spy(endpoint, params=None, user_token=None, timeout=None):
            calls.append((endpoint, dict(params or {})))
            return fake_backend_get(endpoint, params=params, user_token=user_token, timeout=timeout)
        with patch("src.client.backend_client.get", side_effect=_spy):
            res = recommend_routes_and_codeshares(category="cargo", user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        route_calls = [p for ep, p in calls if ep == "/api/routes"]
        self.assertEqual(route_calls[0].get("flownStatus"), "cargo")
        self.assertIn("BR618", res["summary"])

    def test_recommend_unknown_airline_returns_not_found_and_offline_returns_offline(self):
        res_nf = recommend_routes_and_codeshares(airline="NONEXISTENT_AIRLINE_XYZ", user_context=self.auth_user)
        self.assertEqual(res_nf["status"], "NOT_FOUND")
        with patch("src.client.backend_client.get", return_value=None):
            res_off = recommend_routes_and_codeshares(airline="ANA", user_context=self.auth_user)
        self.assertEqual(res_off["status"], "CREWCENTER_OFFLINE")

    def test_agent_intent_dispatch_search_pilot(self):
        resp, trace = self.agent.run("搜尋飛官 EVA001 的資料與飛行檔案", user_context=self.auth_user, return_trace=True)
        self.assertIn("EVA001", resp)
        tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
        self.assertIn("search_pilot_user", tool_names)

    def test_agent_intent_dispatch_atc_rank_gap(self):
        resp, trace = self.agent.run("查詢我的 ATC rank 與距離下一個等級還多久", user_context=self.auth_user, return_trace=True)
        self.assertIn("航管等級", resp)
        tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
        self.assertIn("query_atc_status", tool_names)

    def test_agent_intent_dispatch_mentoring_eligibility(self):
        resp, trace = self.agent.run("檢查我是否滿足 /atc/mentoring 的培訓條件？", user_context=self.auth_user, return_trace=True)
        self.assertIn("mentoring", resp.lower())
        tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
        self.assertIn("query_atc_mentoring_eligibility", tool_names)

    def test_agent_intent_dispatch_live_overview(self):
        resp, trace = self.agent.run("查詢 /live/overview Live 模式機隊總覽與營運狀態", user_context=self.auth_user, return_trace=True)
        self.assertIn("live", resp.lower())
        tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
        self.assertIn("query_live_overview", tool_names)

    def test_agent_intent_dispatch_codeshares_count(self):
        resp, trace = self.agent.run("長榮航空現在有幾個 codeshare 合作夥伴？有哪些航空公司？", user_context=self.auth_user, return_trace=True)
        self.assertIn("Codeshare", resp)
        tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
        self.assertIn("query_codeshare_partners", tool_names)

    def test_agent_intent_dispatch_recommend_codeshare_routes(self):
        resp, trace = self.agent.run("推薦幾條 ANA Codeshare 聯營航線", user_context=self.auth_user, return_trace=True)
        self.assertIn("推薦", resp)
        tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
        self.assertIn("recommend_routes_and_codeshares", tool_names)

if __name__ == "__main__":
    unittest.main()
