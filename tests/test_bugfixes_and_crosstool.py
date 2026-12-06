import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from src.agent import BRVAAgent
from src.memory import AgentMemory
from src.context import UserContext
from src.llm import OfflineRuleProvider
from src.llm.base import LLMResponse
from src.tools.telemetry_tool import analyze_flight_telemetry
from src.tools.simbrief_tool import generate_dispatch


class TestBugfixesAndCrossToolChaining(unittest.TestCase):
    def setUp(self):
        self.memory = AgentMemory()
        self.agent = BRVAAgent(memory=self.memory, llm_provider=OfflineRuleProvider(), enable_enhancements=True)
        self.auth_user = UserContext(
            is_authenticated=True,
            user_id="user_eva_888",
            callsign="EVA001",
            username="Captain Chen",
            rank_name="Senior Captain",
            points=1000.0,
            flight_time_hours=480.5,
            delegation_token="valid_delegation_jwt",
            scopes=["dispatch", "profile:read", "store:read", "routes"],
        )

    # ------------------------------------------------------------------
    # 1. Negation Guard Tests (否定指令絕不可誤觸簽派)
    # ------------------------------------------------------------------
    def test_hitl_negative_rejections_do_not_dispatch(self):
        """Words like '不可以', '不好', '不是', '不要簽派', '取消簽派' must NOT trigger dispatch."""
        for phrase in ["不可以", "不好", "不是", "不要簽派", "取消簽派", "先不要直接簽派", "no", "cancel"]:
            mem = AgentMemory()
            agent = BRVAAgent(memory=mem, llm_provider=OfflineRuleProvider(), enable_enhancements=True)
            agent.run(
                "我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)，請幫我檢查目的地天氣與推薦班次。",
                user_context=self.auth_user,
                verbose=False,
            )
            self.assertIsNotNone(mem.get_pending())

            resp, trace = agent.run(phrase, user_context=self.auth_user, verbose=False, return_trace=True)
            tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
            self.assertNotIn("generate_dispatch", tools, f"Negation '{phrase}' triggered generate_dispatch!")
            self.assertIsNone(mem.get_pending(), f"Pending dispatch should be cleared after '{phrase}'")
            self.assertNotIn("放行成功", resp)

    def test_hitl_negation_with_alternative_query_executes_query_only(self):
        """'先不要簽派，幫我改查 RJAA 34R 天氣' cancels pending and executes weather query instead."""
        self.agent.run(
            "我目前在桃園 (RCTP)，預計開 B78X 飛往成田 (RJAA)，請幫我檢查目的地天氣與推薦班次。",
            user_context=self.auth_user,
            verbose=False,
        )
        self.assertIsNotNone(self.memory.get_pending())

        resp, trace = self.agent.run(
            "先不要簽派，幫我改查 RJAA 34R 天氣",
            user_context=self.auth_user,
            verbose=False,
            return_trace=True,
        )
        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertNotIn("generate_dispatch", tools)
        self.assertIn("fetch_aviation_weather", tools)
        self.assertIn("RJAA", resp)
        self.assertIn("34R", resp)
        self.assertIsNone(self.memory.get_pending())

    def test_direct_dispatch_negated_does_not_dispatch(self):
        """'先不要簽派 BR3，改查它飛哪裡' must query route info without calling generate_dispatch."""
        resp, trace = self.agent.run(
            "先不要簽派 BR3，改查它飛哪裡",
            user_context=self.auth_user,
            verbose=False,
            return_trace=True,
        )
        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertIn("query_flight_route_by_number", tools)
        self.assertNotIn("generate_dispatch", tools)
        self.assertIn("KIAD", resp)
        self.assertNotIn("ACTIVE DISPATCH", resp)

    # ------------------------------------------------------------------
    # 2. Data Sufficiency Gate Tests (資料不足絕不可判定合格)
    # ------------------------------------------------------------------
    def test_telemetry_empty_csv_returns_insufficient_data(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "empty.csv"
            p.write_text("timestamp,phase,ias_kts,gs_kts,alt_ft,vs_fpm,pitch_deg,n1_pct,gear_down,touchdown_g\n", encoding="utf-8")
            res = analyze_flight_telemetry(str(p))
            self.assertFalse(res["success"])
            self.assertEqual(res["status"], "INSUFFICIENT_DATA")
            self.assertFalse(res["data_sufficient"])
            self.assertFalse(res["is_passed"])
            self.assertEqual(res["score"], 0)
            self.assertIn("資料不足", res["summary"])

    def test_telemetry_missing_columns_returns_insufficient_data(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "missing_cols.csv"
            p.write_text("timestamp,phase,gs_kts\n00:01:00,TAXI,15\n00:02:00,TAXI,16\n", encoding="utf-8")
            res = analyze_flight_telemetry(str(p))
            self.assertFalse(res["success"])
            self.assertEqual(res["status"], "INSUFFICIENT_DATA")
            self.assertFalse(res["is_passed"])
            self.assertIn("touchdown_g", res["missing_fields"])

    def test_telemetry_missing_touchdown_phase_returns_insufficient_data(self):
        """A mid-air partial log without landing/touchdown data must NEVER default to 1.2G PASS."""
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "cruise_only.csv"
            p.write_text(
                "timestamp,phase,ias_kts,gs_kts,alt_ft,touchdown_g\n"
                "00:10:00,CRUISE,310,480,37000,1.00\n"
                "00:11:00,CRUISE,310,480,37000,1.00\n",
                encoding="utf-8",
            )
            res = analyze_flight_telemetry(str(p))
            self.assertFalse(res["success"])
            self.assertEqual(res["status"], "INSUFFICIENT_DATA")
            self.assertFalse(res["is_passed"])
            self.assertNotIn("合格 (PASS)", res["summary"])

    def test_agent_telemetry_without_filename_does_not_pass(self):
        """Calling telemetry audit without specifying any CSV must NOT silently pass sample_flight_pass.csv."""
        resp, trace = self.agent.run("幫我審核飛行黑盒子紀錄", verbose=False, return_trace=True)
        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertIn("analyze_flight_telemetry", tools)
        self.assertIn("資料不足", resp)
        self.assertNotIn("合格 (PASS)", resp)

    # ------------------------------------------------------------------
    # 3. Write-Failure Truth Reporting Tests (寫入失敗絕不可回報成功)
    # ------------------------------------------------------------------
    @patch("requests.post")
    def test_simbrief_ok_but_active_dispatch_write_fails_reports_failure(self, mock_post):
        def side_effect(url, **kwargs):
            resp = MagicMock()
            if "/api/dispatch/simbrief" in url:
                resp.status_code = 200
                resp.json.return_value = {
                    "success": True,
                    "data": {"general": {"route": "RCTP RJAA", "initial_altitude": "FL370"}, "fuel": {"plan_ramp": 18000}},
                }
            else:
                resp.status_code = 500
                resp.json.return_value = {"success": False, "error": "Database write failed"}
            return resp

        mock_post.side_effect = side_effect
        res = generate_dispatch("BR184", "B78X", "RCTP", "RJAA", user_context=self.auth_user)
        self.assertEqual(res["status"], "DISPATCH_WRITE_FAILED")
        self.assertFalse(res["active_dispatch_written"])
        self.assertIn("寫入失敗", res["summary"])
        self.assertNotIn("放行成功", res["summary"])

    @patch("requests.post")
    def test_simbrief_unlinked_and_active_dispatch_403_reports_failure(self, mock_post):
        def side_effect(url, **kwargs):
            resp = MagicMock()
            if "/api/dispatch/simbrief" in url:
                resp.status_code = 400
                resp.json.return_value = {"success": False, "simbriefLinked": False, "error": "SimBrief not linked"}
            else:
                resp.status_code = 403
                resp.json.return_value = {"success": False, "error": "Forbidden"}
            return resp

        mock_post.side_effect = side_effect
        res = generate_dispatch("BR184", "B78X", "RCTP", "RJAA", user_context=self.auth_user)
        self.assertEqual(res["status"], "DISPATCH_WRITE_FAILED")
        self.assertFalse(res["active_dispatch_written"])
        self.assertNotIn("完成 Dispatch", res["summary"])
        self.assertIn("寫入失敗", res["summary"])

    # ------------------------------------------------------------------
    # 4. Cross-Tool Chaining Tests (跨 Tool Call 規劃與動態傳遞)
    # ------------------------------------------------------------------
    def test_single_clause_cross_domain_yu_conjunction(self):
        """'幫我查桃園天氣與地面滑行速限 SOP' splits cross-domain '與' into 2 tool calls."""
        resp, trace = self.agent.run("幫我查桃園天氣與地面滑行速限 SOP", verbose=False, return_trace=True)
        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertIn("fetch_aviation_weather", tools)
        self.assertIn("query_flight_sop_and_regulations", tools)
        self.assertIn("RCTP", resp)
        self.assertIn("26", resp)

    @patch("src.tools.crewcenter_pirep_tool.backend_client.get")
    def test_active_dispatch_chains_into_destination_weather(self, mock_get):
        """'查目前的簽派放行單狀態，順便檢查目的地天氣' resolves arrival ICAO from active dispatch."""
        mock_get.return_value = {
            "success": True,
            "data": {
                "activeDispatch": {
                    "flightNumber": "BR130",
                    "originICAO": "RCTP",
                    "destinationICAO": "RJBB",
                    "aircraftType": "B78X",
                }
            },
        }
        resp, trace = self.agent.run(
            "查詢我目前的簽派放行單狀態，順便檢查目的地天氣",
            user_context=self.auth_user,
            verbose=False,
            return_trace=True,
        )
        wx_calls = [s for s in trace if s["type"] == "tool_call" and s["tool"] == "fetch_aviation_weather"]
        self.assertEqual(len(wx_calls), 1)
        self.assertEqual(wx_calls[0]["args"]["icao"], "RJBB")
        self.assertIn("BR130", resp)
        self.assertIn("RJBB", resp)

    def test_both_airports_weather_chaining_for_flight_number(self):
        """'查詢 BR3 航線，順便檢查起飛與目的地兩邊天氣' checks both KIAD and RCTP."""
        resp, trace = self.agent.run(
            "查詢 BR3 航線，順便檢查起飛與目的地兩邊天氣",
            user_context=self.auth_user,
            verbose=False,
            return_trace=True,
        )
        wx_calls = [s for s in trace if s["type"] == "tool_call" and s["tool"] == "fetch_aviation_weather"]
        self.assertEqual(len(wx_calls), 2)
        self.assertEqual({c["args"]["icao"] for c in wx_calls}, {"KIAD", "RCTP"})
        self.assertIn("KIAD", resp)
        self.assertIn("RCTP", resp)

    @patch("src.tools.store_catalog_tool.backend_client.get")
    @patch("src.tools.user_profile_tool.backend_client.get")
    def test_profile_and_store_affordability_cross_tool_synthesis(self, mock_prof_get, mock_store_get):
        """'查我的點數夠不夠買商城商品' chains profile + store and computes affordability."""
        mock_prof_get.return_value = {
            "success": True,
            "user": {"userId": "u1", "callsign": "EVA001", "points": 1000, "totalFlightTime": 6000},
        }
        mock_store_get.return_value = {
            "success": True,
            "items": [
                {"id": "i1", "name": "包機特許券", "price": 500, "isActive": True},
                {"id": "i2", "name": "VIP 卡", "price": 1500, "isActive": True},
            ],
        }
        resp, trace = self.agent.run(
            "查我的點數夠不夠買商城商品",
            user_context=self.auth_user,
            verbose=False,
            return_trace=True,
        )
        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertEqual(tools, ["query_pilot_profile", "query_store_catalog"])
        self.assertIn("跨工具點數購買力評估", resp)
        self.assertIn("包機特許券", resp)
        self.assertIn("尚差 500 pts", resp)

    def test_online_llm_iterative_cross_tool_followup(self):
        """When online LLM sees unmapped sub-clause after tool 1, it chains follow-up tool 2."""
        mock_llm = MagicMock()
        mock_llm.is_available.return_value = True
        mock_llm.provider_name = "gemini"
        mock_llm.model_name = "gemini-3.5-flash-lite"
        mock_llm.generate.return_value = LLMResponse(
            content='{"steps": [{"tool": "query_flight_sop_and_regulations", "args": {"query": "側風安全限制"}, "sub_goal": "補充側風 SOP"}]}',
            model="gemini-3.5-flash-lite",
            provider="gemini",
        )
        agent = BRVAAgent(memory=AgentMemory(), llm_provider=mock_llm, enable_enhancements=True)
        resp, trace = agent.run(
            "查 RCTP 05L 天氣，順便給我進場風險備忘建議",
            verbose=False,
            return_trace=True,
        )
        tools = [s["tool"] for s in trace if s["type"] == "tool_call"]
        self.assertIn("fetch_aviation_weather", tools)
        self.assertIn("query_flight_sop_and_regulations", tools)
        self.assertIn("RCTP", resp)


if __name__ == "__main__":
    unittest.main()
