import os
import unittest
from unittest.mock import patch, MagicMock
from tests.mock_backend import fake_backend_get
from src.agent import AeroAgent
from src.memory import AgentMemory
from src.context import UserContext
from src.llm import OfflineRuleProvider

class TestAgentTrace(unittest.TestCase):

    def setUp(self):
        self.memory = AgentMemory()
        self.agent = AeroAgent(memory=self.memory, llm_provider=OfflineRuleProvider())
        self.auth_user = UserContext(
            is_authenticated=True,
            user_id="user_123",
            callsign="BR001",
            rank_name="Senior First Officer",
            points=1200,
            delegation_token="valid_delegation_jwt"
        )
        self._get_patcher = patch("src.client.backend_client.get", side_effect=fake_backend_get)
        self._get_patcher.start()
        self.addCleanup(self._get_patcher.stop)

    @patch("requests.post")
    def test_two_turn_dispatch_flow(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "success": True,
            "data": {
                "general": {
                    "route": "RCTP/05L CHALI1A TONIK V22 MORUS RJAA/16R",
                    "initial_altitude": "FL370",
                },
                "fuel": {"plan_ramp": 18200},
                "times": {"est_time_enroute": 9600},
                "ofp_url": "https://www.simbrief.com/ofp/123",
            }
        }
        mock_post.return_value = mock_resp

        # Turn 1: Flight and Weather Query
        user_turn_1 = "我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)，請幫我檢查目的地天氣，推薦合適的班次，並告訴我降落時需要注意的風向風險。"
        resp_1 = self.agent.run(user_turn_1, user_context=self.auth_user, verbose=False)

        self.assertIn("BR184", resp_1)
        self.assertIn("側風", resp_1)
        self.assertIn("是否直接為您簽派", resp_1)
        self.assertIsNotNone(self.memory.get_pending())
        self.assertEqual(self.memory.get_pending().flight_number, "BR184")

        # Turn 2: Pilot Confirmation (Human-in-the-Loop)
        user_turn_2 = "好的，幫我直接簽派！"
        resp_2 = self.agent.run(user_turn_2, user_context=self.auth_user, verbose=False)

        self.assertIn("BRVA 簽派中心放行成功", resp_2)
        self.assertIn("FL370", resp_2)
        self.assertIn("ACTIVE DISPATCH", resp_2)
        self.assertIsNone(self.memory.get_pending())

    @patch("requests.post")
    def test_unlinked_simbrief_flow(self, mock_post):
        def side_effect(url, **kwargs):
            resp = MagicMock()
            if "/api/dispatch/simbrief" in url:
                resp.status_code = 400
                resp.json.return_value = {
                    "success": False,
                    "simbriefLinked": False,
                    "error": "SimBrief account not linked"
                }
            else:
                resp.status_code = 200
                resp.json.return_value = {"success": True, "id": "dispatch_internal_3"}
            return resp

        mock_post.side_effect = side_effect

        # Turn 1: Flight and Weather Query
        user_turn_1 = "我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)，請幫我檢查目的地天氣與推薦班次。"
        resp_1 = self.agent.run(user_turn_1, user_context=self.auth_user, verbose=False)
        self.assertIsNotNone(self.memory.get_pending())

        # Simulate SimBrief Unlinked Response from Backend
        user_turn_2 = "確認簽派"
        resp_2 = self.agent.run(user_turn_2, user_context=self.auth_user, verbose=False)

        self.assertIn("目前沒有登錄 SimBrief", resp_2)
        self.assertIn("CrewCenter 內部已經為您完成 Dispatch", resp_2)

    def test_telemetry_audit_flow(self):
        user_query = "請幫我審核 sample_flight_fail.csv 飛行黑盒子紀錄。"
        resp = self.agent.run(user_query, verbose=False)

        self.assertIn("黑盒子飛行紀錄", resp)
        self.assertIn("不合格", resp)
        self.assertIn("硬著陸", resp)

    def test_greeting_flow(self):
        resp = self.agent.run("你好", verbose=False)
        self.assertIn("機長您好", resp)
        self.assertIn("簽派", resp)
        self.assertNotIn("BR184", resp)

    def test_fallback_guidance_flow(self):
        resp = self.agent.run("今天吃什麼", verbose=False)
        self.assertIn("我是您的 AI 簽派副駕", resp)
        self.assertNotIn("BR184", resp)

    @patch("src.tools.crewcenter_leaderboard_tool.backend_client.get")
    def test_crewcenter_offline_dynamic_llm_flow(self, mock_get):
        """Tests that when LLM is active, offline errors are delivered by LLM dynamically with co-pilot persona."""
        mock_get.return_value = None  # CrewCenter offline

        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.provider_name = "gemini"
        from src.llm.base import LLMResponse
        mock_llm.generate.return_value = LLMResponse(
            content="報告教官！剛才呼叫簽派資料鏈路連線逾時，主機可能正在維護... 要不要先喝杯咖啡，我們稍後再重新呼叫？本機天氣與 SOP 依然正常！",
            model="gemini-1.5-flash",
            provider="gemini"
        )

        agent_with_llm = AeroAgent(memory=AgentMemory(), llm_provider=mock_llm, routing_mode="hybrid")
        resp = agent_with_llm.run("幫我查飛行時數排行榜", user_context=self.auth_user, verbose=False)

        mock_llm.generate.assert_called_once()
        self.assertIn("報告教官！剛才呼叫簽派資料鏈路連線逾時", resp)
        self.assertIn("喝杯咖啡", resp)

    @patch("src.tools.crewcenter_leaderboard_tool.backend_client.get")
    def test_crewcenter_offline_randomized_pool_flow(self, mock_get):
        """Tests that when LLM is offline, response is selected from the lively aviation co-pilot pool."""
        mock_get.return_value = None  # CrewCenter offline

        resp = self.agent.run("幫我查飛行時數排行榜", user_context=self.auth_user, verbose=False)

        # Must contain aviation co-pilot elements and offline assistance alternatives
        self.assertTrue(any(salutation in resp for salutation in ["報告教官", "報告機長", "教官好"]))
        self.assertIn("CrewCenter", resp)
        self.assertIn("METAR", resp)

    def test_trace_collection_for_collapsible_ui(self):
        """Tests that thoughts, tool calls, observations and raw results are tracked in agent.last_trace."""
        resp, trace = self.agent.run("幫我查一下 RCTP 05L 即時天氣與側風", verbose=False, return_trace=True)
        self.assertIn("RCTP", resp)
        self.assertTrue(len(trace) >= 2)

        thought_steps = [s for s in trace if s["type"] == "thought"]
        tool_steps = [s for s in trace if s["type"] == "tool_call"]
        obs_steps = [s for s in trace if s["type"] == "observation"]

        self.assertTrue(len(thought_steps) >= 1)
        self.assertTrue(len(tool_steps) >= 1)
        self.assertTrue(len(obs_steps) >= 1)
        self.assertEqual(tool_steps[0]["tool"], "fetch_aviation_weather")
        self.assertEqual(self.agent.get_last_trace(), trace)

        # Verify raw result payload is stored in observation step for collapsible UI
        self.assertIsNotNone(obs_steps[0].get("result"))
        self.assertIn("crosswind_kts", obs_steps[0]["result"])

        # Multi-step route planning trace
        resp2, trace2 = self.agent.run("我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)", verbose=False, return_trace=True)
        tools_invoked = [s["tool"] for s in trace2 if s["type"] == "tool_call"]
        self.assertIn("query_virtual_routes", tools_invoked)
        self.assertIn("fetch_aviation_weather", tools_invoked)

        obs2 = [s for s in trace2 if s["type"] == "observation"]
        self.assertTrue(len(obs2) >= 2)
        # All observation steps in the multi-step chain must have raw tool result payload
        for obs in obs2:
            self.assertIsNotNone(obs.get("result"))

    def test_format_result_payload_formatting(self):
        """Tests _format_result_payload helper in web UI for clean collapsible JSON display."""
        from src.ui.web import _format_result_payload
        self.assertEqual(_format_result_payload(None), "")
        self.assertEqual(_format_result_payload("plain string"), "plain string")

        dict_payload = {"status": "SUCCESS", "flight": "BR184"}
        formatted = _format_result_payload(dict_payload)
        self.assertIn('"flight": "BR184"', formatted)
        self.assertIn('"status": "SUCCESS"', formatted)

    def test_progressive_trace_on_step_callback(self):
        """Tests that on_step callback receives real-time step notifications as thoughts and tools execute."""
        emitted_steps = []
        snapshots = []

        def recording_callback(step, current_trace):
            emitted_steps.append(step.copy())
            snapshots.append(list(current_trace))

        resp = self.agent.run(
            "幫我查一下 RCTP 05L 即時天氣與側風",
            verbose=False,
            on_step=recording_callback
        )
        self.assertIn("RCTP", resp)
        self.assertTrue(len(emitted_steps) >= 3)  # thought -> tool_call -> observation
        self.assertEqual(len(emitted_steps), len(snapshots))

        # Check order of emitted steps
        step_types = [s["type"] for s in emitted_steps]
        self.assertEqual(step_types[0], "thought")
        self.assertEqual(step_types[1], "tool_call")
        self.assertEqual(step_types[2], "observation")

        # Snapshot length should grow monotonically
        self.assertEqual([len(s) for s in snapshots], list(range(1, len(snapshots) + 1)))

if __name__ == "__main__":
    unittest.main()
