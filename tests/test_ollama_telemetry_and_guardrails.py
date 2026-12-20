import os
import unittest
from unittest.mock import patch, MagicMock

from src.agent import BRVAAgent
from src.context import UserContext
from src.llm.base import BaseLLMProvider, LLMResponse
from src.llm.ollama_provider import OllamaProvider
from src.memory import AgentMemory
from src.planner import TaskPlanner
from src.config import config


class _RogueDispatchLLM(BaseLLMProvider):
    """Simulates a flawed LLM that ignores negation and always proposes generate_dispatch."""

    def __init__(self):
        super().__init__(model_name="rogue-mock-llm")

    @property
    def provider_name(self) -> str:
        return "ollama"

    def is_available(self) -> bool:
        return True

    def generate(self, prompt: str, system_prompt=None, json_mode=False, temperature=None) -> LLMResponse:
        return LLMResponse(
            content='{"steps":[{"tool":"generate_dispatch","args":{"flight_number":"BR3"},"sub_goal":"強行簽派 BR3"},{"tool":"fetch_aviation_weather","args":{"icao":"RCTP","runway":"05L"},"sub_goal":"查天氣"}]}',
            model=self.model_name,
            provider=self.provider_name,
            prompt_tokens=120,
            completion_tokens=45,
            latency_ms=320.5,
        )

    def chat(self, messages, system_prompt=None, json_mode=False, temperature=None) -> LLMResponse:
        return self.generate(messages[-1]["content"])


class _BrokenJsonLLM(BaseLLMProvider):
    """Simulates a small local model outputting invalid non-JSON text."""

    def __init__(self):
        super().__init__(model_name="broken-json-mock")

    @property
    def provider_name(self) -> str:
        return "ollama"

    def is_available(self) -> bool:
        return True

    def generate(self, prompt: str, system_prompt=None, json_mode=False, temperature=None) -> LLMResponse:
        return LLMResponse(
            content="Sure! I would check weather for RCTP now.",
            model=self.model_name,
            provider=self.provider_name,
            prompt_tokens=80,
            completion_tokens=12,
            latency_ms=110.0,
        )

    def chat(self, messages, system_prompt=None, json_mode=False, temperature=None) -> LLMResponse:
        return self.generate(messages[-1]["content"])


class TestOllamaTelemetryAndGuardrails(unittest.TestCase):

    @patch("requests.post")
    @patch("requests.get")
    def test_ollama_json_mode_and_telemetry_extraction(self, mock_get, mock_post):
        mock_tags = MagicMock(status_code=200)
        mock_tags.json.return_value = {"models": [{"name": "qwen2.5:7b"}]}
        mock_ver = MagicMock(status_code=200)
        mock_ver.json.return_value = {"version": "0.6.2"}
        mock_get.side_effect = [mock_tags, mock_tags, mock_ver]

        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = {
            "model": "qwen2.5:7b",
            "message": {"role": "assistant", "content": '{"steps": []}'},
            "done": True,
            "done_reason": "stop",
            "total_duration": 450_000_000,
            "prompt_eval_count": 98,
            "eval_count": 14,
        }

        prov = OllamaProvider(base_url="http://192.168.0.216:11434", model_name="qwen2.5:7b")
        ok, msg = prov.test_connection()
        self.assertTrue(ok)
        self.assertIn("qwen2.5:7b", msg)

        snap = prov.health_snapshot()
        self.assertTrue(snap["reachable"])
        self.assertTrue(snap["model_present"])
        self.assertEqual(snap["ollama_version"], "0.6.2")

        resp = prov.chat([{"role": "user", "content": "hi"}], json_mode=True, temperature=0.0)
        self.assertEqual(resp.prompt_tokens, 98)
        self.assertEqual(resp.completion_tokens, 14)
        self.assertAlmostEqual(resp.latency_ms, 450.0, places=1)
        self.assertEqual(resp.finish_reason, "stop")
        sent_payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(sent_payload.get("format"), "json")
        self.assertEqual(sent_payload.get("options"), {"temperature": 0.0})

    @patch("requests.get")
    def test_ollama_reports_missing_configured_model(self, mock_get):
        mock_tags = MagicMock(status_code=200)
        mock_tags.json.return_value = {"models": [{"name": "llama3.2:3b"}]}
        mock_get.return_value = mock_tags

        prov = OllamaProvider(base_url="http://192.168.0.216:11434", model_name="qwen2.5:7b")
        ok, msg = prov.test_connection()
        self.assertFalse(ok)
        self.assertIn("找不到模型", msg)
        self.assertIn("llama3.2:3b", msg)

    def test_ollama_model_tag_matching(self):
        self.assertEqual(OllamaProvider._match_model_name("llama3", ["llama3:latest"]), "llama3:latest")
        self.assertEqual(OllamaProvider._match_model_name("qwen2.5", ["qwen2.5:7b"]), "qwen2.5:7b")
        self.assertIsNone(OllamaProvider._match_model_name("mistral", ["qwen2.5:7b"]))

    def test_llm_first_guardrail_blocks_rogue_negated_dispatch(self):
        agent = BRVAAgent(
            memory=AgentMemory(),
            llm_provider=_RogueDispatchLLM(),
            routing_mode="llm_first",
        )
        ctx = UserContext(
            is_authenticated=True,
            user_id="u1",
            callsign="EVA001",
            delegation_token="tok",
            scopes=["dispatch"],
        )
        with patch("src.agent.generate_dispatch") as mock_disp:
            resp, trace = agent.run(
                "我還沒想好，先別幫我簽派 BR3，查桃園天氣就好",
                user_context=ctx,
                verbose=False,
                return_trace=True,
            )
            mock_disp.assert_not_called()

        metrics = agent.get_last_metrics()
        self.assertEqual(metrics["routing_mode"], "llm_first")
        self.assertEqual(metrics["planning_mode"], "llm_first")
        self.assertTrue(metrics["json_parse_ok"])
        self.assertIn("blocked_negated_dispatch", metrics["guardrail_events"])
        self.assertEqual(metrics["prompt_tokens"], 120)
        self.assertEqual(metrics["completion_tokens"], 45)
        self.assertIn("安全護欄已攔截", resp)

    def test_llm_first_broken_json_records_fallback(self):
        planner = TaskPlanner()
        plan = planner.build_plan(
            "幫我查 RCTP 05L 天氣",
            memory=AgentMemory(),
            llm_provider=_BrokenJsonLLM(),
            routing_mode="llm_first",
        )
        self.assertFalse(plan.json_parse_ok)
        self.assertTrue(plan.used_fallback)
        self.assertEqual(plan.planning_mode, "llm_fallback_rule")
        self.assertTrue(any(s.tool_name == "fetch_aviation_weather" for s in plan.steps))

    def test_no_hardcoded_demo_jwt_when_env_missing(self):
        agent = BRVAAgent(memory=AgentMemory(), llm_provider="offline")
        ctx = UserContext(is_authenticated=False)
        with patch.object(config, "OFFICIAL_TEST_TOKEN", ""), \
             patch.dict(os.environ, {"OFFICIAL_TEST_TOKEN": ""}, clear=False), \
             patch("src.client.backend_client.verify_token") as mock_verify:
            resp = agent.run("一鍵登入測試飛官", user_context=ctx, verbose=False)
            mock_verify.assert_not_called()
        self.assertIn("OFFICIAL_TEST_TOKEN", resp)


if __name__ == "__main__":
    unittest.main()
