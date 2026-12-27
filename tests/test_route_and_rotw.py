import unittest
from unittest.mock import patch
from tests.mock_backend import fake_backend_get
from src.agent import AeroAgent
from src.memory import AgentMemory
from src.context import UserContext
from src.llm import OfflineRuleProvider
from src.tools.route_tool import find_route_by_flight_number, query_flight_route_by_number, query_virtual_routes
from src.tools.crewcenter_codeshare_tool import recommend_routes_and_codeshares

class TestRouteAndROTW(unittest.TestCase):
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

    def test_find_route_by_flight_number_br3(self):
        # BR3 should resolve to KIAD -> RCTP with B789, NOT RCTP -> RJAA!
        route = find_route_by_flight_number("BR3")
        self.assertIsNotNone(route)
        self.assertEqual(route["dep"], "KIAD")
        self.assertEqual(route["arr"], "RCTP")
        self.assertEqual(route["aircraft"], "B789")
        self.assertIn("15h", route["flight_time"])

    def test_find_route_by_flight_number_numeric_equivalence(self):
        # 3 or BR03 or EVA3 should resolve to BR3
        r1 = find_route_by_flight_number("3")
        self.assertIsNotNone(r1)
        self.assertEqual(r1["dep"], "KIAD")
        self.assertEqual(r1["arr"], "RCTP")

        r2 = find_route_by_flight_number("EVA 3")
        self.assertIsNotNone(r2)
        self.assertEqual(r2["dep"], "KIAD")
        self.assertEqual(r2["arr"], "RCTP")

    def test_find_route_by_flight_number_br184(self):
        route = find_route_by_flight_number("BR184")
        self.assertIsNotNone(route)
        self.assertEqual(route["dep"], "RCTP")
        self.assertEqual(route["arr"], "RJAA")
        self.assertIn("B78", route["aircraft"])

    def test_find_route_unknown_flight(self):
        route = find_route_by_flight_number("BR9999")
        self.assertIsNone(route)

    def test_query_flight_route_by_number_success(self):
        res = query_flight_route_by_number("BR3", user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertEqual(res["route"]["dep"], "KIAD")
        self.assertEqual(res["route"]["arr"], "RCTP")
        self.assertIn("KIAD", res["summary"])
        self.assertIn("RCTP", res["summary"])
        self.assertIn("B789", res["summary"])

    def test_query_flight_route_by_number_not_found(self):
        res = query_flight_route_by_number("BR9999", user_context=self.auth_user)
        self.assertEqual(res["status"], "NOT_FOUND")
        self.assertIn("查無航班資訊", res["summary"])
        self.assertIn("BR9999", res["summary"])

    def test_rotw_route_recommendation(self):
        res = recommend_routes_and_codeshares(category="rotw", user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertTrue(res["recommended_count"] >= 2)
        self.assertIn("ROTW", res["summary"])
        self.assertIn("2.0x", res["summary"])
        self.assertIn("雙倍哩程", res["summary"])

    def test_general_recommendation_includes_rotw(self):
        res = recommend_routes_and_codeshares(user_context=self.auth_user)
        self.assertEqual(res["status"], "SUCCESS")
        self.assertTrue(res["recommended_count"] >= 1)
        self.assertIn("BR", res["summary"])

    def test_agent_dispatch_br3_correct_city_pair(self):
        # Dispatching BR3 MUST NOT default to RCTP -> RJAA
        resp, trace = self.agent.run("簽派 BR3", user_context=self.auth_user, return_trace=True)
        self.assertIn("KIAD", resp)
        self.assertIn("RCTP", resp)
        self.assertNotIn("RJAA 🛬", resp)
        tool_calls = [s for s in trace if s.get("type") == "tool_call"]
        self.assertEqual(len(tool_calls), 2)
        tool_names = [s.get("tool") for s in tool_calls]
        self.assertIn("query_flight_route_by_number", tool_names)
        self.assertTrue(any(t in ("generate_dispatch", "generate_simbrief_dispatch") for t in tool_names))
        call_repr = " ".join(str(s.get("args") or s.get("content") or "") for s in tool_calls)
        self.assertIn("KIAD", call_repr)
        self.assertIn("RCTP", call_repr)
        self.assertIn("B789", call_repr)

    def test_agent_dispatch_unknown_flight_no_false_fallback(self):
        # Dispatching an unlisted flight must NOT falsely dispatch RCTP -> RJAA!
        resp, trace = self.agent.run("幫我簽派 BR9999", user_context=self.auth_user, return_trace=True)
        self.assertIn("查無航班編號", resp)
        self.assertIn("BR9999", resp)
        self.assertNotIn("ACTIVE DISPATCH", resp)
        self.assertNotIn("RJAA 🛬", resp)

    def test_agent_query_flight_route_intent(self):
        resp, trace = self.agent.run("查詢 BR3 航班航線與指派機型", user_context=self.auth_user, return_trace=True)
        self.assertIn("KIAD", resp)
        self.assertIn("RCTP", resp)
        self.assertIn("B789", resp)
        tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
        self.assertIn("query_flight_route_by_number", tool_names)

    def test_agent_rotw_recommendation_intent(self):
        resp, trace = self.agent.run("推薦本週 ROTW 每週精選雙倍哩程航線", user_context=self.auth_user, return_trace=True)
        self.assertIn("ROTW", resp)
        self.assertIn("2.0x", resp)
        tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
        self.assertIn("recommend_routes_and_codeshares", tool_names)

    def test_agent_long_nonexistent_flight_br99999999_no_fallback(self):
        """5+ digit unknown flights like BR99999999 must report NOT_FOUND, never fallback to RCTP->RJAA."""
        for prompt in ["幫我簽派 BR99999999", "查詢 BR99999999", "BR99999999 飛哪裡", "BR99999999"]:
            ag = AeroAgent(memory=AgentMemory(), llm_provider=OfflineRuleProvider(), enable_enhancements=True)
            resp, trace = ag.run(prompt, user_context=self.auth_user, return_trace=True)
            tool_names = [s.get("tool") for s in trace if s.get("type") == "tool_call"]
            self.assertIn("query_flight_route_by_number", tool_names, f"Missing lookup for: {prompt}")
            self.assertNotIn("generate_dispatch", tool_names)
            self.assertNotIn("query_virtual_routes", tool_names)
            self.assertIn("BR99999999", resp)
            self.assertTrue("查無航班" in resp or "未找到航班" in resp)

    @patch("src.tools.route_tool.backend_client.get")
    def test_live_api_exact_flight_br99_prioritized_over_codeshare_and_suffix(self, mock_get):
        """When live /api/routes returns BR99 among NH99/BR990, exact BR99 and formatted flightTime win."""
        mock_get.return_value = {
            "data": [
                {"routeNumber": "NH99", "departureICAO": "RJTT", "arrivalICAO": "VHHH", "aircraft": ["A321"], "estFlightTime": 250},
                {"routeNumber": "BR99", "departureICAO": "RCTP", "arrivalICAO": "EGLL", "aircraft": ["B789", "B78X"], "estFlightTime": 810, "flightTime": "13h 30m"},
                {"routeNumber": "BR990", "departureICAO": "RCTP", "arrivalICAO": "VHHH", "aircraft": ["A321"], "estFlightTime": 110},
            ]
        }
        route = find_route_by_flight_number("BR99")
        self.assertIsNotNone(route)
        self.assertEqual(route["flight_number"], "BR99")
        self.assertEqual(route["dep"], "RCTP")
        self.assertEqual(route["arr"], "EGLL")
        self.assertEqual(route["flight_time"], "13h 30m")
        self.assertEqual(route["source"], "backend_api")

        with patch("requests.post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.json.return_value = {
                "success": True,
                "data": {"general": {"route": "RCTP EGLL", "initial_altitude": "38000"}, "fuel": {"plan_ramp": 95000}},
            }
            resp, trace = self.agent.run("幫我簽派 BR99", user_context=self.auth_user, return_trace=True)
            dispatch_calls = [s for s in trace if s.get("type") == "tool_call" and s.get("tool") == "generate_dispatch"]
            self.assertEqual(len(dispatch_calls), 1)
            self.assertEqual(dispatch_calls[0]["args"]["dep_icao"], "RCTP")
            self.assertEqual(dispatch_calls[0]["args"]["arr_icao"], "EGLL")
            self.assertEqual(dispatch_calls[0]["args"]["aircraft_type"], "B789")
            self.assertIn("EGLL", resp)

    def test_multi_aircraft_route_br95_normalizes_primary_icao_and_honors_filter(self):
        """BR95 ('B789/B78X') extracts clean primary ICAO 'B789', and query_virtual_routes honors aircraft filter."""
        with patch("src.tools.route_tool.backend_client.get", return_value=None):
            empty_a321 = query_virtual_routes("RCTP", "RJAA", aircraft_type="A321")
            self.assertEqual(empty_a321, [])

        resp, trace = self.agent.run("幫我簽派 BR95", user_context=self.auth_user, return_trace=True)
        dispatch_calls = [s for s in trace if s.get("type") == "tool_call" and s.get("tool") == "generate_dispatch"]
        self.assertEqual(len(dispatch_calls), 1)
        self.assertEqual(dispatch_calls[0]["args"]["dep_icao"], "RCTP")
        self.assertEqual(dispatch_calls[0]["args"]["arr_icao"], "LIMC")
        self.assertEqual(dispatch_calls[0]["args"]["aircraft_type"], "B789")

if __name__ == "__main__":
    unittest.main()
