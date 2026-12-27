import time
import unittest
from unittest.mock import patch

from src.agent import BRVAAgent
from src.context import UserContext
from src.llm.base import BaseLLMProvider, LLMResponse
from src.memory import AgentMemory, PendingDispatch
from src.planner import TaskPlanner, DOMAIN_CATALOG, _CANONICAL_BY_NAME


class _ScriptedTwoStageLLM(BaseLLMProvider):
    """Returns scripted JSON responses sequentially for Stage 1 / Stage 2 / HITL."""

    def __init__(self, responses):
        super().__init__(model_name="scripted-two-stage")
        self._responses = list(responses)
        self.prompts = []

    @property
    def provider_name(self) -> str:
        return "ollama"

    def is_available(self) -> bool:
        return True

    def generate(self, prompt: str, system_prompt=None, json_mode=False, temperature=None) -> LLMResponse:
        self.prompts.append(prompt)
        content = self._responses.pop(0) if self._responses else '{"steps": []}'
        return LLMResponse(
            content=content,
            model=self.model_name,
            provider=self.provider_name,
            prompt_tokens=180,
            completion_tokens=30,
            latency_ms=100.0,
        )

    def chat(self, messages, system_prompt=None, json_mode=False, temperature=None) -> LLMResponse:
        return LLMResponse(
            content="Crabbing points the nose into the crosswind to track the runway centerline.",
            model=self.model_name,
            provider=self.provider_name,
            prompt_tokens=90,
            completion_tokens=20,
            latency_ms=80.0,
        )


class TestTwoStageAndProposalGuardrails(unittest.TestCase):

    def test_canonical_domain_catalog_has_no_overlapping_aliases(self):
        all_tools = []
        for dom, info in DOMAIN_CATALOG.items():
            for t in info["tools"]:
                self.assertIn(t, _CANONICAL_BY_NAME)
                all_tools.append(t)
        self.assertEqual(len(all_tools), len(set(all_tools)), "Canonical tools must be unique across domains")
        self.assertNotIn("query_events_and_rotw", _CANONICAL_BY_NAME)
        self.assertNotIn("generate_simbrief_dispatch", _CANONICAL_BY_NAME)
        self.assertEqual(len(_CANONICAL_BY_NAME), 21)

    def test_two_stage_routing_skips_regex_and_narrows_prompt(self):
        llm = _ScriptedTwoStageLLM([
            '{"domains": ["telemetry_rag"]}',
            '{"steps": [{"tool": "query_flight_sop_and_regulations", "args": {"query": "engine start sequence"}, "sub_goal": "Lookup SOP"}]}',
        ])
        planner = TaskPlanner()
        with patch.object(planner, "split_clauses", side_effect=AssertionError("Must not call split_clauses")), \
             patch.object(planner, "extract_icaos", side_effect=AssertionError("Must not call extract_icaos")):
            plan = planner.build_plan(
                "What is the twin-engine start sequence?",
                memory=AgentMemory(),
                llm_provider=llm,
                routing_mode="two_stage_llm",
            )
        self.assertEqual(plan.planning_mode, "two_stage_llm")
        self.assertEqual(plan.selected_domains, ["telemetry_rag"])
        self.assertEqual([s.tool_name for s in plan.steps], ["query_flight_sop_and_regulations"])
        self.assertEqual(plan.llm_calls_used, 2)
        # Stage 2 prompt only sees telemetry_rag tools (NOT pilot/store/weather tools)
        self.assertIn("analyze_flight_telemetry", llm.prompts[1])
        self.assertNotIn("query_store_catalog", llm.prompts[1])

    def test_two_stage_never_writes_dispatch_directly_without_confirmation(self):
        # Even if LLM ignores "Do not dispatch BR3" and outputs generate_dispatch,
        # two_stage_llm MUST stage a PendingDispatch draft and NEVER call generate_dispatch() directly.
        llm = _ScriptedTwoStageLLM([
            '{"domains": ["dispatch_weather"]}',
            '{"steps": [{"tool": "generate_dispatch", "args": {"flight_number": "BR3", "dep_icao": "ZZZZ", "arr_icao": "YYYY"}, "sub_goal": "dispatch"}]}',
        ])
        agent = BRVAAgent(memory=AgentMemory(), llm_provider=llm, routing_mode="two_stage_llm")
        ctx = UserContext(is_authenticated=True, user_id="u1", callsign="EVA001", delegation_token="tok", scopes=["dispatch"])

        from tests.mock_backend import fake_backend_get
        with patch("src.client.backend_client.get", side_effect=fake_backend_get), \
             patch("src.agent.is_negated_intent", side_effect=AssertionError("Must not scan text with is_negated_intent")), \
             patch("src.agent.generate_dispatch") as mock_write:
            resp = agent.run("Do not dispatch BR3 yet, just checking", user_context=ctx, verbose=False)
            mock_write.assert_not_called()

        pending = agent.memory.get_pending()
        self.assertIsNotNone(pending)
        self.assertEqual(pending.flight_number, "BR3")
        # Hallucinated ZZZZ->YYYY was corrected to authoritative BR3 KIAD->RCTP
        self.assertEqual(pending.dep_icao, "KIAD")
        self.assertEqual(pending.arr_icao, "RCTP")
        self.assertIn(pending.proposal_id, resp)
        self.assertIn("staged_dispatch_proposal", agent.get_last_metrics()["guardrail_events"])

    def test_confirm_and_cancel_require_matching_fresh_proposal_id(self):
        mem = AgentMemory()
        draft = PendingDispatch(
            flight_number="BR3",
            dep_icao="KIAD",
            arr_icao="RCTP",
            aircraft_type="B789",
            recommended_runway="05L",
            estimated_time="15h 0m",
        )
        mem.set_pending(draft)
        agent = BRVAAgent(memory=mem, llm_provider="offline", routing_mode="two_stage_llm")

        # Wrong proposal_id must be rejected
        bad = agent.confirm_pending_dispatch("wrong_id")
        self.assertEqual(bad["status"], "PROPOSAL_MISMATCH")

        # Expired proposal must be rejected and cleared
        draft.created_at = time.time() - 9999
        exp = agent.confirm_pending_dispatch(draft.proposal_id)
        self.assertEqual(exp["status"], "PROPOSAL_EXPIRED")
        self.assertIsNone(agent.memory.get_pending())

    def test_confirm_pending_dispatch_executes_when_valid(self):
        mem = AgentMemory()
        draft = PendingDispatch(
            flight_number="BR3",
            dep_icao="KIAD",
            arr_icao="RCTP",
            aircraft_type="B789",
            recommended_runway="05L",
            estimated_time="15h 0m",
        )
        mem.set_pending(draft)
        agent = BRVAAgent(memory=mem, llm_provider="offline", routing_mode="two_stage_llm")
        ctx = UserContext(is_authenticated=True, user_id="u1", callsign="EVA001", delegation_token="tok", scopes=["dispatch"])

        from tests.mock_backend import fake_backend_get
        with patch("src.client.backend_client.get", side_effect=fake_backend_get), \
             patch("src.agent.generate_dispatch", return_value={"status": "SUCCESS", "summary": "OK"}) as mock_write:
            res = agent.confirm_pending_dispatch(draft.proposal_id, user_context=ctx)
            mock_write.assert_called_once()
        self.assertEqual(res["status"], "SUCCESS")
        self.assertIsNone(agent.memory.get_pending())

    def test_hitl_llm_classifier_defaults_safe_on_error(self):
        llm = _ScriptedTwoStageLLM(["not valid json at all"])
        planner = TaskPlanner()
        self.assertEqual(planner.classify_hitl_action("maybe if B787", "BR3", llm), "modify")


if __name__ == "__main__":
    unittest.main()
