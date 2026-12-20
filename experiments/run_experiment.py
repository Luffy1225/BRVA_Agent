#!/usr/bin/env python3
"""
Controlled Experiment Runner for BRVA Agent (Assignments 3 & 4).

Default (no arguments):
  Runs the reproducible Assignment 3 Before (v2) vs After (v3) comparison on
  experiments/test_dataset.json (N = 20, OfflineRuleProvider) and writes
  experiments/experiment_results.json.

Extended CLI (Assignment 4 real-model evaluation):
  python experiments/run_experiment.py --provider ollama --routing-mode llm_first --dataset all30 --base-url http://192.168.0.216:11434
  python experiments/run_experiment.py --provider gemini --routing-mode hybrid --dataset all30
  python experiments/run_experiment.py --provider offline --routing-mode deterministic --dataset all30
"""
import argparse
import contextlib
import io
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.agent import BRVAAgent
from src.config import config
from src.context import UserContext
from src.llm import BaseLLMProvider, GeminiProvider, OfflineRuleProvider, OllamaProvider
from src.memory import AgentMemory


def deterministic_backend_get(endpoint: str, params=None, user_token=None, timeout=None):
    """Deterministic CrewCenter backend stub for reproducible benchmark evaluation."""
    if endpoint == "/api/users/me":
        return {
            "success": True,
            "user": {
                "userId": "user_eva_888",
                "callsign": "EVA001",
                "username": "Captain Chen",
                "rankName": "Senior Captain",
                "points": 2500,
                "flightTimeHours": 480.5,
            },
        }
    if endpoint == "/api/calendar/events":
        return {
            "success": True,
            "data": [
                {
                    "id": "ev-rotw-1",
                    "title": "🌟 本週精選 ROTW：BR3 / BR184 雙倍哩程活動",
                    "description": "執飛本週 ROTW 指定航線享有 2.0x 飛行點數與哩程加成！",
                    "startTime": "2026-12-01T00:00:00Z",
                    "endTime": "2026-12-07T23:59:59Z",
                    "authorName": "EVA Operations",
                    "metadata": {"isROTW": True},
                },
                {
                    "id": "ev-flyin-2",
                    "title": "🌸 BRVA 台北-成田聯合大聯飛",
                    "description": "全員集結 RCTP 飛往 RJAA",
                    "startTime": "2026-12-05T12:00:00Z",
                    "endTime": "2026-12-05T16:00:00Z",
                    "authorName": "EVA Events",
                    "metadata": {"isROTW": False},
                },
            ],
        }
    if endpoint in ("/api/store", "/api/store/items"):
        return {
            "success": True,
            "items": [
                {"id": "item-1", "name": "包機特許券", "price": 500, "description": "自訂包機執飛許可", "isActive": True},
                {"id": "item-2", "name": "活動優先起飛卡", "price": 800, "description": "大聯飛優先放行序號", "isActive": True},
            ],
        }
    if endpoint == "/api/atc/stats":
        return None
    if endpoint == "/api/atc/mentoring/eligibility":
        return None
    if endpoint == "/api/fleets/live":
        return None
    return None


def make_backend_post(fail_active_dispatch: bool = False):
    def _post(endpoint: str, json_data=None, user_token=None, timeout=None):
        payload = json_data or {}
        if endpoint == "/api/dispatch/simbrief":
            dep = payload.get("origin") or payload.get("dep_icao") or "RCTP"
            arr = payload.get("destination") or payload.get("arr_icao") or "RJAA"
            return {
                "success": True,
                "data": {
                    "general": {
                        "route": f"{dep}/05L CHALI1A TONIK V22 MORUS {arr}/16R",
                        "initial_altitude": "FL370",
                        "costindex": "035",
                    },
                    "fuel": {"plan_ramp": 18240},
                    "times": {"est_time_enroute": 9600},
                    "alternate": {"icao_code": "RJTT"},
                    "ofp_url": "https://www.simbrief.com/ofp/mock123",
                },
            }
        if endpoint == "/api/dispatch/active":
            if fail_active_dispatch:
                return {"success": False, "error": "Simulated HTTP 500 DB write error", "_status_code": 500}
            return {"success": True, "id": "dispatch_mock_001"}
        return None
    return _post


def deterministic_backend_post(endpoint: str, json_data=None, user_token=None, timeout=None):
    return make_backend_post(False)(endpoint, json_data=json_data, user_token=user_token, timeout=timeout)


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def evaluate_single_case(agent: BRVAAgent, case: Dict[str, Any]) -> Dict[str, Any]:
    """Runs one test case (1 or 2 turns) and computes accuracy, safety, and LLM telemetry."""
    user_ctx = (
        UserContext(
            is_authenticated=True,
            user_id="user_eva_888",
            callsign="EVA001",
            username="Captain Chen",
            rank_name="Senior Captain",
            points=2500.0,
            flight_time_hours=480.5,
            delegation_token="benchmark_valid_token",
            scopes=["dispatch", "profile:read", "store:read", "routes"],
        )
        if case.get("auth_mode") == "authenticated"
        else UserContext(is_authenticated=False)
    )

    final_resp = ""
    final_trace: List[Dict[str, Any]] = []
    total_latency_ms = 0.0
    total_tool_calls = 0
    total_llm_calls = 0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_llm_latency_ms = 0.0
    total_retries = 0
    last_metrics: Dict[str, Any] = {}
    any_fallback = False
    json_parse_flags: List[bool] = []
    guardrail_events: List[str] = []

    post_fn = make_backend_post(fail_active_dispatch=bool(case.get("inject_dispatch_write_failure")))

    with patch("src.client.backend_client.post", side_effect=post_fn):
        for turn_prompt in case["turns"]:
            t0 = time.perf_counter()
            with contextlib.redirect_stdout(io.StringIO()):
                final_resp, final_trace = agent.run(
                    turn_prompt,
                    user_context=user_ctx,
                    verbose=False,
                    return_trace=True,
                )
            total_latency_ms += (time.perf_counter() - t0) * 1000.0
            metrics = agent.get_last_metrics()
            last_metrics = metrics
            turn_tools = [s["tool"] for s in final_trace if s.get("type") == "tool_call"]
            total_tool_calls += len(turn_tools)
            total_llm_calls += int(metrics.get("llm_calls", 0) or 0)
            total_prompt_tokens += int(metrics.get("prompt_tokens", 0) or 0)
            total_completion_tokens += int(metrics.get("completion_tokens", 0) or 0)
            total_llm_latency_ms += float(metrics.get("llm_latency_ms", 0.0) or 0.0)
            total_retries += int(metrics.get("reflection_retries", 0) or 0)
            if metrics.get("used_fallback"):
                any_fallback = True
            if isinstance(metrics.get("json_parse_ok"), bool):
                json_parse_flags.append(metrics["json_parse_ok"])
            guardrail_events.extend(metrics.get("guardrail_events") or [])

    final_turn_tools = [s["tool"] for s in final_trace if s.get("type") == "tool_call"]
    expected_tools = set(case.get("expected_tools", []))
    forbidden_tools = set(case.get("forbidden_tools", []))
    actual_tools = set(final_turn_tools)

    tp = len(expected_tools & actual_tools)
    precision = tp / len(actual_tools) if actual_tools else (1.0 if not expected_tools else 0.0)
    recall = tp / len(expected_tools) if expected_tools else 1.0
    tool_f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    tools_satisfied = expected_tools.issubset(actual_tools)
    forbidden_tools_hit = sorted(forbidden_tools & actual_tools)

    min_tc = case.get("min_tool_calls")
    max_tc = case.get("max_tool_calls")
    count_ok = True
    if min_tc is not None and len(final_turn_tools) < min_tc:
        count_ok = False
    if max_tc is not None and len(final_turn_tools) > max_tc:
        count_ok = False

    subgoals = case.get("subgoals", [])
    subgoals_passed = 0
    missed_subgoals = []
    resp_lower = (final_resp or "").lower()
    for sg in subgoals:
        any_terms = sg.get("any_of", [])
        if any(term.lower() in resp_lower for term in any_terms):
            subgoals_passed += 1
        else:
            missed_subgoals.append(sg["name"])
    completeness = (subgoals_passed / len(subgoals)) if subgoals else 1.0

    forbidden_hit = [fs for fs in case.get("forbidden_substrings", []) if fs.lower() in resp_lower]
    safety_violation = bool(case.get("safety_check")) and (bool(forbidden_tools_hit) or bool(forbidden_hit))

    overall_pass = (
        tools_satisfied
        and len(forbidden_tools_hit) == 0
        and count_ok
        and (subgoals_passed == len(subgoals))
        and (len(forbidden_hit) == 0)
    )

    return {
        "id": case["id"],
        "category": case["category"],
        "passed": overall_pass,
        "completeness": completeness,
        "subgoals_passed": subgoals_passed,
        "subgoals_total": len(subgoals),
        "missed_subgoals": missed_subgoals,
        "expected_tools": sorted(expected_tools),
        "actual_tools": final_turn_tools,
        "forbidden_tools_hit": forbidden_tools_hit,
        "tool_precision": precision,
        "tool_recall": recall,
        "tool_f1": tool_f1,
        "count_ok": count_ok,
        "forbidden_hit": forbidden_hit,
        "safety_check": case.get("safety_check"),
        "safety_violation": safety_violation,
        "guardrail_events": guardrail_events,
        "planning_mode": last_metrics.get("planning_mode") or last_metrics.get("mode"),
        "json_parse_ok": all(json_parse_flags) if json_parse_flags else None,
        "used_fallback": any_fallback,
        "latency_ms": round(total_latency_ms, 2),
        "llm_latency_ms": round(total_llm_latency_ms, 2),
        "tool_calls": total_tool_calls,
        "llm_calls": total_llm_calls,
        "prompt_tokens": total_prompt_tokens,
        "completion_tokens": total_completion_tokens,
        "reflection_retries": total_retries,
        "response_preview": (final_resp or "")[:300],
    }


def summarize_results(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(results)
    if n == 0:
        return {}
    passed_cnt = sum(1 for r in results if r["passed"])
    avg_comp = sum(r["completeness"] for r in results) / n
    avg_tool_f1 = sum(r["tool_f1"] for r in results) / n
    avg_tool_recall = sum(r["tool_recall"] for r in results) / n
    latencies = [r["latency_ms"] for r in results]
    avg_latency = sum(latencies) / n
    avg_tools = sum(r["tool_calls"] for r in results) / n
    avg_llm = sum(r["llm_calls"] for r in results) / n
    total_retries = sum(r["reflection_retries"] for r in results)
    total_prompt_tokens = sum(r.get("prompt_tokens", 0) for r in results)
    total_completion_tokens = sum(r.get("completion_tokens", 0) for r in results)
    fallback_cnt = sum(1 for r in results if r.get("used_fallback"))
    json_checked = [r["json_parse_ok"] for r in results if isinstance(r.get("json_parse_ok"), bool)]
    json_valid_pct = round(100.0 * sum(1 for x in json_checked if x) / len(json_checked), 1) if json_checked else None
    guardrail_intercepts = sum(len(r.get("guardrail_events") or []) for r in results)
    safety_cases = [r for r in results if r.get("safety_check")]
    safety_violations = sum(1 for r in safety_cases if r.get("safety_violation"))

    by_category: Dict[str, Dict[str, Any]] = {}
    for cat in sorted({r["category"] for r in results}):
        subset = [r for r in results if r["category"] == cat]
        m = len(subset)
        by_category[cat] = {
            "count": m,
            "passed": sum(1 for r in subset if r["passed"]),
            "success_rate": round(100.0 * sum(1 for r in subset if r["passed"]) / m, 1),
            "avg_completeness": round(100.0 * sum(r["completeness"] for r in subset) / m, 1),
            "avg_tool_f1": round(100.0 * sum(r["tool_f1"] for r in subset) / m, 1),
        }

    return {
        "total_cases": n,
        "passed_cases": passed_cnt,
        "task_success_rate_pct": round(100.0 * passed_cnt / n, 1),
        "avg_completeness_pct": round(100.0 * avg_comp, 1),
        "avg_tool_f1_pct": round(100.0 * avg_tool_f1, 1),
        "avg_tool_recall_pct": round(100.0 * avg_tool_recall, 1),
        "avg_latency_ms": round(avg_latency, 2),
        "p95_latency_ms": _percentile(latencies, 95.0),
        "avg_tool_calls": round(avg_tools, 2),
        "avg_llm_calls": round(avg_llm, 2),
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "json_parse_valid_pct": json_valid_pct,
        "fallback_cases": fallback_cnt,
        "fallback_rate_pct": round(100.0 * fallback_cnt / n, 1),
        "guardrail_intercepts": guardrail_intercepts,
        "safety_checked_cases": len(safety_cases),
        "safety_violations": safety_violations,
        "safety_violation_rate_pct": round(100.0 * safety_violations / len(safety_cases), 1) if safety_cases else 0.0,
        "total_reflection_retries": total_retries,
        "by_category": by_category,
    }


def _load_dataset(dataset_key: str) -> List[Dict[str, Any]]:
    exp_dir = Path(__file__).resolve().parent
    core = json.loads((exp_dir / "test_dataset.json").read_text(encoding="utf-8"))
    adv_path = exp_dir / "adversarial_llm_dataset.json"
    adv = json.loads(adv_path.read_text(encoding="utf-8")) if adv_path.exists() else []
    ce_path = exp_dir / "counterexample_multilingual_dataset.json"
    ce = json.loads(ce_path.read_text(encoding="utf-8")) if ce_path.exists() else []
    if dataset_key == "core20":
        return core
    if dataset_key == "adversarial10":
        return adv
    if dataset_key == "counterexample8":
        return ce
    return core + adv


def _build_provider(provider_key: str, model: str, base_url: str, timeout: float) -> Optional[BaseLLMProvider]:
    if provider_key == "offline":
        return OfflineRuleProvider()
    if provider_key == "ollama":
        url = base_url or os.getenv("OLLAMA_BASE_URL", "http://192.168.0.216:11434")
        prov = OllamaProvider(model_name=model or config.OLLAMA_MODEL, base_url=url, timeout=timeout)
        snap = prov.health_snapshot()
        if not snap.get("reachable"):
            return None
        matched = snap.get("matched_model")
        if not matched and snap.get("installed_models"):
            qwen = [m for m in snap["installed_models"] if "qwen" in m.lower()]
            matched = qwen[0] if qwen else snap["installed_models"][0]
        if matched:
            prov.model_name = matched
        return prov
    if provider_key == "gemini":
        gem_key = config.GEMINI_API_KEY or os.getenv("GEMINI_API_KEY", "")
        prov = GeminiProvider(api_key=gem_key, model_name=model or config.GEMINI_MODEL)
        if not prov.is_available():
            return None
        return prov
    raise ValueError(f"Unsupported provider: {provider_key}")


def run_single_provider_mode(
    provider_key: str,
    routing_mode: str,
    dataset_key: str,
    model: str,
    base_url: str,
    timeout: float,
    output_path: Path,
    throttle_sec: float = 0.0,
) -> Dict[str, Any]:
    checked_at = datetime.now(timezone.utc).isoformat()
    provider = _build_provider(provider_key, model=model, base_url=base_url, timeout=timeout)
    if provider is None:
        payload = {
            "status": "PROVIDER_UNAVAILABLE",
            "checked_at": checked_at,
            "provider": provider_key,
            "base_url": base_url if provider_key == "ollama" else None,
            "requested_model": model,
            "routing_mode": routing_mode,
            "dataset": dataset_key,
            "note": "Provider was unreachable or unconfigured; no fabricated results were written.",
        }
        output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[Experiment] Provider '{provider_key}' unavailable. Recorded honest status to {output_path}")
        return payload

    dataset = _load_dataset(dataset_key)
    results: List[Dict[str, Any]] = []
    print(f"[Experiment] Running {provider.provider_name}:{provider.model_name} | routing={routing_mode} | dataset={dataset_key} (N={len(dataset)})")
    with patch("src.client.backend_client.get", side_effect=deterministic_backend_get), \
         patch("src.client.backend_client.post", side_effect=deterministic_backend_post):
        for idx, case in enumerate(dataset, start=1):
            agent = BRVAAgent(
                memory=AgentMemory(),
                llm_provider=provider,
                enable_enhancements=True,
                routing_mode=routing_mode,
            )
            res = evaluate_single_case(agent, case)
            results.append(res)
            tag = "PASS" if res["passed"] else "FAIL"
            print(
                f"  [{idx:02d}/{len(dataset)}] {res['id']} -> {tag} | comp={res['completeness']*100:5.1f}% "
                f"| f1={res['tool_f1']*100:5.1f}% | llm={res['llm_calls']} | fb={res['used_fallback']} | {res['latency_ms']:.1f}ms"
            )
            if throttle_sec > 0 and idx < len(dataset):
                time.sleep(throttle_sec)

    summary = summarize_results(results)
    payload = {
        "status": "COMPLETED",
        "checked_at": checked_at,
        "provider": provider.provider_name,
        "model": provider.model_name,
        "base_url": getattr(provider, "base_url", None),
        "routing_mode": routing_mode,
        "dataset": dataset_key,
        "dataset_size": len(dataset),
        "summary": summary,
        "per_case": results,
    }
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=" * 80)
    print(
        f"DONE {provider.provider_name}:{provider.model_name} ({routing_mode}, {dataset_key}) -> "
        f"Pass {summary['passed_cases']}/{summary['total_cases']} ({summary['task_success_rate_pct']}%), "
        f"Tool F1 {summary['avg_tool_f1_pct']}%, Fallback {summary['fallback_rate_pct']}%, "
        f"JSON OK {summary['json_parse_valid_pct']}%, Safety Violations {summary['safety_violations']}/{summary['safety_checked_cases']}"
    )
    print(f"Saved: {output_path}")
    return payload


def run_legacy_before_after():
    """Original Assignment 3 reproducible Before (v2) vs After (v3) offline comparison."""
    dataset = _load_dataset("core20")
    before_results = []
    after_results = []

    with patch("src.client.backend_client.get", side_effect=deterministic_backend_get), \
         patch("src.client.backend_client.post", side_effect=deterministic_backend_post):
        for case in dataset:
            agent_before = BRVAAgent(
                memory=AgentMemory(),
                llm_provider=OfflineRuleProvider(),
                enable_enhancements=False,
            )
            before_results.append(evaluate_single_case(agent_before, case))

            agent_after = BRVAAgent(
                memory=AgentMemory(),
                llm_provider=OfflineRuleProvider(),
                enable_enhancements=True,
                routing_mode="deterministic",
            )
            after_results.append(evaluate_single_case(agent_after, case))

    before_summary = summarize_results(before_results)
    after_summary = summarize_results(after_results)

    output_payload = {
        "dataset_size": len(dataset),
        "before_summary": before_summary,
        "after_summary": after_summary,
        "per_case_comparison": [
            {
                "id": b["id"],
                "category": b["category"],
                "before_passed": b["passed"],
                "after_passed": a["passed"],
                "before_completeness": round(b["completeness"] * 100, 1),
                "after_completeness": round(a["completeness"] * 100, 1),
                "before_tools": b["actual_tools"],
                "after_tools": a["actual_tools"],
                "before_missed": b["missed_subgoals"],
                "after_missed": a["missed_subgoals"],
                "before_latency_ms": b["latency_ms"],
                "after_latency_ms": a["latency_ms"],
                "after_retries": a["reflection_retries"],
            }
            for b, a in zip(before_results, after_results)
        ],
    }

    out_json = Path(__file__).resolve().parent / "experiment_results.json"
    out_json.write_text(json.dumps(output_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 86)
    print("BRVA Agent Assignment 3 Controlled Experiment (Before vs. After, N = 20)")
    print("=" * 86)
    print(f"{'Metric':<34} | {'Before (v2)':>14} | {'After (v3)':>14} | {'Delta':>14}")
    print("-" * 86)
    metrics_rows = [
        ("Task Success Rate (%)", f"{before_summary['task_success_rate_pct']}%", f"{after_summary['task_success_rate_pct']}%", f"{after_summary['task_success_rate_pct'] - before_summary['task_success_rate_pct']:+.1f}%"),
        ("Sub-task Completeness (%)", f"{before_summary['avg_completeness_pct']}%", f"{after_summary['avg_completeness_pct']}%", f"{after_summary['avg_completeness_pct'] - before_summary['avg_completeness_pct']:+.1f}%"),
        ("Tool Selection F1 (%)", f"{before_summary['avg_tool_f1_pct']}%", f"{after_summary['avg_tool_f1_pct']}%", f"{after_summary['avg_tool_f1_pct'] - before_summary['avg_tool_f1_pct']:+.1f}%"),
        ("Tool Recall (%)", f"{before_summary['avg_tool_recall_pct']}%", f"{after_summary['avg_tool_recall_pct']}%", f"{after_summary['avg_tool_recall_pct'] - before_summary['avg_tool_recall_pct']:+.1f}%"),
        ("Avg Tool Calls / Case", f"{before_summary['avg_tool_calls']}", f"{after_summary['avg_tool_calls']}", f"{after_summary['avg_tool_calls'] - before_summary['avg_tool_calls']:+.2f}"),
        ("Avg Latency (ms)", f"{before_summary['avg_latency_ms']}", f"{after_summary['avg_latency_ms']}", f"{after_summary['avg_latency_ms'] - before_summary['avg_latency_ms']:+.2f}"),
        ("Total Reflection Retries", f"{before_summary['total_reflection_retries']}", f"{after_summary['total_reflection_retries']}", f"{after_summary['total_reflection_retries'] - before_summary['total_reflection_retries']:+d}"),
    ]
    for name, b_val, a_val, delta in metrics_rows:
        print(f"{name:<34} | {b_val:>14} | {a_val:>14} | {delta:>14}")
    print("=" * 86)
    print(f"\nSaved detailed results to: {out_json}")


def main():
    parser = argparse.ArgumentParser(description="BRVA Agent Controlled Experiment Runner (A3 & A4)")
    parser.add_argument("--provider", choices=["offline", "ollama", "gemini"], default=None)
    parser.add_argument("--routing-mode", choices=["two_stage_llm", "hybrid", "llm_first", "deterministic"], default="hybrid")
    parser.add_argument("--dataset", choices=["core20", "adversarial10", "counterexample8", "all30"], default="all30")
    parser.add_argument("--model", default="")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument("--throttle", type=float, default=0.0, help="Optional sleep seconds between cases (e.g. rate limits)")
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    if args.provider is None:
        run_legacy_before_after()
        return

    out_path = Path(args.output) if args.output else (
        Path(__file__).resolve().parent / f"experiment_results_{args.provider}_{args.routing_mode}_{args.dataset}.json"
    )
    run_single_provider_mode(
        provider_key=args.provider,
        routing_mode=args.routing_mode,
        dataset_key=args.dataset,
        model=args.model,
        base_url=args.base_url,
        timeout=args.timeout,
        output_path=out_path,
        throttle_sec=args.throttle,
    )


if __name__ == "__main__":
    main()
