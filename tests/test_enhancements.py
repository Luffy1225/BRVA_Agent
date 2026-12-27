import unittest
from unittest.mock import patch, MagicMock
from tests.mock_backend import fake_backend_get
from src.agent import BRVAAgent
from src.memory import AgentMemory, WorkingMemory
from src.context import UserContext
from src.planner import TaskPlanner
from src.reflector import SelfReflector, MAX_PLAN_STEPS, MAX_REFLECTION_RETRIES
from src.llm import OfflineRuleProvider
from src.llm.base import LLMResponse


class TestAssignment3Enhancements(unittest.TestCase):
    def setUp(self):
        self.memory = AgentMemory()
        self.agent = BRVAAgent(memory=self.memory, llm_provider=OfflineRuleProvider(), enable_enhancements=True)
        self.baseline = BRVAAgent(memory=AgentMemory(), llm_provider=OfflineRuleProvider(), enable_enhancements=False)
        self.auth_user = UserContext(
            is_authenticated=True,
            user_id="user_eva_888",
            callsign="EVA001",
            username="Captain Chen",
            rank_name="Senior Captain",
            points=2500.0,
            flight_time_hours=480.5,
            delegation_token="valid_delegation_jwt",
            scopes=["dispatch", "profile:read", "store:read", "routes"],
        )
        self.guest_user = UserContext(is_authenticated=False)
        self._get_patcher = patch("src.client.backend_client.get", side_effect=fake_backend_get)
        self._get_patcher.start()
        self.addCleanup(self._get_patcher.stop)

    def test_compound_multi_tool_planning_and_execution(self):
        """Compound request (Weather + SOP + Route) must execute all 3 sub-tasks without early return."""
        query = "幫我查 RCTP 05L 天氣，順便確認雙發客機發動機啟動順序 SOP，再推薦從 RCTP 到 RJAA 的航班"
        resp, trace = self.agent.run(query, user_context=self.auth_user, verbose=False, return_trace=True)

        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertIn("fetch_aviation_weather", tools)
        self.assertIn("query_flight_sop_and_regulations", tools)
        self.assertIn("query_virtual_routes", tools)
        self.assertIn("RCTP", resp)
        self.assertIn("2 -> 1", resp)
        self.assertIn("BR184", resp)

    def test_multi_airport_weather_comparison(self):
        """Comparing 2 airports in one query must emit 2 weather tool calls instead of dropping the 2nd."""
        query = "比較 RCTP 05L 和 RJAA 16R 的天氣與側風分量"
        resp, trace = self.agent.run(query, user_context=self.auth_user, verbose=False, return_trace=True)

        wx_calls = [s for s in trace if s["type"] == "tool_call" and s["tool"] == "fetch_aviation_weather"]
        self.assertEqual(len(wx_calls), 2)
        icaos_called = {s["args"]["icao"] for s in wx_calls}
        self.assertEqual(icaos_called, {"RCTP", "RJAA"})
        self.assertIn("RCTP", resp)
        self.assertIn("RJAA", resp)

    def test_non_hardcoded_icao_and_paraphrased_intent(self):
        """Supports paraphrased wind questions and non-hardcoded airports like RCSS, RCKH, KSFO."""
        q1 = "KSFO 28R 跑道現在吹什麼風？適合落地嗎？"
        resp1, trace1 = self.agent.run(q1, verbose=False, return_trace=True)
        tools1 = [s["tool"] for s in trace1 if s["type"] == "tool_call"]
        self.assertEqual(tools1, ["fetch_aviation_weather"])
        self.assertIn("KSFO", resp1)
        self.assertIn("28R", resp1)

        q2 = "我想查從 RCSS 飛往 RCKH 的 A321 班機有哪些，順便看高雄 09 跑道側風"
        resp2, trace2 = self.agent.run(q2, verbose=False, return_trace=True)
        tools2 = [s["tool"] for s in trace2 if s["type"] == "tool_call"]
        self.assertIn("query_virtual_routes", tools2)
        self.assertIn("fetch_aviation_weather", tools2)
        self.assertIn("RCKH", resp2)

    def test_multi_turn_working_memory_anaphora_resolution(self):
        """WorkingMemory resolves airport & flight references across conversation turns."""
        # Turn 1: Ask weather for RJAA 16R
        self.agent.run("查 RJAA 16R 即時天氣", verbose=False)
        self.assertEqual(self.memory.working_memory.last_icao, "RJAA")
        self.assertEqual(self.memory.working_memory.last_runway, "16R")

        # Turn 2: Follow-up changing only runway
        resp2, trace2 = self.agent.run("那換成 34R 跑道再算一次側風", verbose=False, return_trace=True)
        wx_calls = [s for s in trace2 if s["type"] == "tool_call" and s["tool"] == "fetch_aviation_weather"]
        self.assertEqual(len(wx_calls), 1)
        self.assertEqual(wx_calls[0]["args"]["icao"], "RJAA")
        self.assertEqual(wx_calls[0]["args"]["runway"], "34R")
        self.assertIn("RJAA", resp2)
        self.assertIn("34R", resp2)

    def test_multi_turn_flight_destination_dependency(self):
        """Follow-up referencing '這班的目的地天氣' resolves from WorkingMemory."""
        self.agent.run("查詢 BR184 飛哪裡、用什麼機型", user_context=self.auth_user, verbose=False)
        self.assertEqual(self.memory.working_memory.last_flight_number, "BR184")
        self.assertEqual(self.memory.working_memory.last_arr_icao, "RJAA")

        resp2, trace2 = self.agent.run("幫我確認這班的目的地天氣與側風風險", user_context=self.auth_user, verbose=False, return_trace=True)
        wx_calls = [s for s in trace2 if s["type"] == "tool_call" and s["tool"] == "fetch_aviation_weather"]
        self.assertEqual(len(wx_calls), 1)
        self.assertEqual(wx_calls[0]["args"]["icao"], "RJAA")
        self.assertIn("RJAA", resp2)

    def test_self_refine_relaxes_strict_aircraft_filter(self):
        """When query_virtual_routes returns empty with strict aircraft (e.g. A321 for KLAX), Reflector relaxes filter."""
        query = "幫我查 RCTP 飛往 KLAX 的 A321 航班"
        resp, trace = self.agent.run(query, verbose=False, return_trace=True)

        route_calls = [s for s in trace if s["type"] == "tool_call" and s["tool"] == "query_virtual_routes"]
        self.assertEqual(len(route_calls), 2)
        self.assertEqual(route_calls[0]["args"]["aircraft_type"], "A321")
        self.assertIsNone(route_calls[1]["args"]["aircraft_type"])
        self.assertIn("自我修正", resp)
        self.assertIn("BR", resp)
        self.assertIn("B77W", resp)

    def test_self_reflection_telemetry_safety_grounding(self):
        """Failed telemetry + rule question triggers Self-Reflection to verify RAG exam criteria."""
        query = "幫我審核 sample_flight_fail.csv 飛行紀錄，並說明觸犯哪些扣分與一票否決規範？"
        resp, trace = self.agent.run(query, verbose=False, return_trace=True)

        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertIn("analyze_flight_telemetry", tools)
        self.assertIn("query_flight_sop_and_regulations", tools)
        self.assertIn("硬著陸", resp)
        self.assertIn("1.6G", resp)

    def test_partial_failure_isolation_unauthenticated_compound(self):
        """In compound query with unauthenticated user, private tool is isolated while public tools succeed."""
        query = "查我的點數餘額，順便查 RCTP 05L 天氣，還有地面滑行速限 SOP"
        resp, trace = self.agent.run(query, user_context=self.guest_user, verbose=False, return_trace=True)

        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertIn("query_pilot_profile", tools)
        self.assertIn("fetch_aviation_weather", tools)
        self.assertIn("query_flight_sop_and_regulations", tools)
        self.assertIn("權限隔離提醒", resp)
        self.assertIn("RCTP", resp)
        self.assertIn("26", resp)

    def test_loop_control_deduplication_and_step_cap(self):
        """Duplicate sub-clauses are deduplicated and plan steps are strictly bounded by MAX_PLAN_STEPS."""
        query = "查 RCTP 05L 天氣，順便查 RCTP 05L 天氣，再查 RCTP 05L 天氣"
        resp, trace = self.agent.run(query, verbose=False, return_trace=True)
        wx_calls = [s for s in trace if s["type"] == "tool_call" and s["tool"] == "fetch_aviation_weather"]
        self.assertEqual(len(wx_calls), 1)
        self.assertLessEqual(len([s for s in trace if s["type"] == "tool_call"]), MAX_PLAN_STEPS)

    def test_llm_hybrid_planner_and_context_chat(self):
        """When deterministic planner finds 0 steps and LLM is online, LLM hybrid planner validates tool JSON."""
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.provider_name = "gemini"
        mock_llm.model_name = "gemini-3.5-flash-lite"
        mock_llm.generate.return_value = LLMResponse(
            content='{"steps": [{"tool": "fetch_aviation_weather", "args": {"icao": "VHHH", "runway": "07L"}, "sub_goal": "查詢香港天氣"}]}',
            model="gemini-3.5-flash-lite",
            provider="gemini",
        )

        agent = BRVAAgent(memory=AgentMemory(), llm_provider=mock_llm, enable_enhancements=True)
        resp, trace = agent.run("請問香港那邊現在飛起來穩嗎？", verbose=False, return_trace=True)
        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertEqual(tools, ["fetch_aviation_weather"])
        self.assertIn("VHHH", resp)

    def test_baseline_vs_enhanced_compound_difference(self):
        """Verifies baseline truncates compound query while enhanced completes all sub-tasks."""
        query = "查我的點數餘額，順便查 RCTP 05L 天氣"
        b_resp, b_trace = self.baseline.run(query, user_context=self.auth_user, verbose=False, return_trace=True)
        e_resp, e_trace = self.agent.run(query, user_context=self.auth_user, verbose=False, return_trace=True)

        b_tools = [s["tool"] for s in b_trace if s["type"] == "tool_call"]
        e_tools = [s["tool"] for s in e_trace if s["type"] == "tool_call"]

        self.assertEqual(b_tools, ["query_pilot_profile"])
        self.assertNotIn("RCTP", b_resp)

        self.assertEqual(e_tools, ["query_pilot_profile", "fetch_aviation_weather"])
        self.assertIn("RCTP", e_resp)


if __name__ == "__main__":
    unittest.main()
