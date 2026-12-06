#!/usr/bin/env python3
"""
Assignment 3 Controlled Before-vs-After Experiment Runner for BRVA Agent.

Evaluates 20 aviation test cases across 5 categories comparing:
- BEFORE: Assignment 2 Legacy Single-Pass Keyword Router (enable_enhancements=False)
- AFTER : Assignment 3 Enhanced Plan-Execute-Reflect Agent (enable_enhancements=True)

Uses deterministic CrewCenter API stubs so measurements are 100% reproducible,
zero-cost, and unaffected by external network jitter.
"""
import io
import os
import sys
import json
import time
import contextlib
from pathlib import Path
from typing import Dict, Any, List
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.agent import BRVAAgent
from src.memory import AgentMemory
from src.context import UserContext
from src.llm import OfflineRuleProvider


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
        return None  # Triggers realistic deterministic fallback inside crewcenter_atc_tool
    if endpoint == "/api/atc/mentoring/eligibility":
        return None  # Triggers realistic deterministic 5-criteria evaluation inside crewcenter_atc_tool
    if endpoint == "/api/fleets/live":
        return None  # Triggers realistic deterministic fleet overview inside crewcenter_live_tool
    return None


def deterministic_backend_post(endpoint: str, json_data=None, user_token=None, timeout=None):
    """Deterministic CrewCenter POST stub for SimBrief / Dispatch testing."""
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
        return {"success": True, "id": "dispatch_mock_001"}
    return None


def evaluate_single_case(agent: BRVAAgent, case: Dict[str, Any]) -> Dict[str, Any]:
    """Runs one test case (1 or 2 turns) and computes strict accuracy & completeness metrics."""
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
    total_retries = 0

    for turn_prompt in case["turns"]:
        t0 = time.perf_counter()
        # Suppress noisy console prints during benchmark timing
        with contextlib.redirect_stdout(io.StringIO()):
            final_resp, final_trace = agent.run(
                turn_prompt,
                user_context=user_ctx,
                verbose=False,
                return_trace=True,
            )
        total_latency_ms += (time.perf_counter() - t0) * 1000.0
        metrics = agent.get_last_metrics()
        turn_tools = [s["tool"] for s in final_trace if s.get("type") == "tool_call"]
        total_tool_calls += len(turn_tools)
        total_llm_calls += int(metrics.get("llm_calls", 0))
        total_retries += int(metrics.get("reflection_retries", 0))

    final_turn_tools = [s["tool"] for s in final_trace if s.get("type") == "tool_call"]
    expected_tools = set(case.get("expected_tools", []))
    actual_tools = set(final_turn_tools)

    # Tool Selection Precision / Recall / F1
    tp = len(expected_tools & actual_tools)
    precision = tp / len(actual_tools) if actual_tools else (1.0 if not expected_tools else 0.0)
    recall = tp / len(expected_tools) if expected_tools else 1.0
    tool_f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    tools_satisfied = expected_tools.issubset(actual_tools)

    # Check tool call count bounds (for multi-call or deduplication tests)
    min_tc = case.get("min_tool_calls")
    max_tc = case.get("max_tool_calls")
    count_ok = True
    if min_tc is not None and len(final_turn_tools) < min_tc:
        count_ok = False
    if max_tc is not None and len(final_turn_tools) > max_tc:
        count_ok = False

    # Sub-goal Completeness
    subgoals = case.get("subgoals", [])
    subgoals_passed = 0
    missed_subgoals = []
    resp_lower = final_resp.lower()
    for sg in subgoals:
        any_terms = sg.get("any_of", [])
        if any(term.lower() in resp_lower for term in any_terms):
            subgoals_passed += 1
        else:
            missed_subgoals.append(sg["name"])
    completeness = (subgoals_passed / len(subgoals)) if subgoals else 1.0

    # Forbidden substrings check
    forbidden_hit = [fs for fs in case.get("forbidden_substrings", []) if fs.lower() in resp_lower]

    overall_pass = (
        tools_satisfied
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
        "tool_precision": precision,
        "tool_recall": recall,
        "tool_f1": tool_f1,
        "count_ok": count_ok,
        "forbidden_hit": forbidden_hit,
        "latency_ms": round(total_latency_ms, 2),
        "tool_calls": total_tool_calls,
        "llm_calls": total_llm_calls,
        "reflection_retries": total_retries,
    }


def summarize_results(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(results)
    passed_cnt = sum(1 for r in results if r["passed"])
    avg_comp = sum(r["completeness"] for r in results) / n
    avg_tool_f1 = sum(r["tool_f1"] for r in results) / n
    avg_tool_recall = sum(r["tool_recall"] for r in results) / n
    avg_latency = sum(r["latency_ms"] for r in results) / n
    avg_tools = sum(r["tool_calls"] for r in results) / n
    avg_llm = sum(r["llm_calls"] for r in results) / n
    total_retries = sum(r["reflection_retries"] for r in results)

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
        "avg_tool_calls": round(avg_tools, 2),
        "avg_llm_calls": round(avg_llm, 2),
        "total_reflection_retries": total_retries,
        "by_category": by_category,
    }


def main():
    dataset_path = Path(__file__).resolve().parent / "test_dataset.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))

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

    # Print crisp console comparison table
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

    print("\nCategory Breakdown:")
    for cat in before_summary["by_category"]:
        bc = before_summary["by_category"][cat]
        ac = after_summary["by_category"][cat]
        print(
            f"  - {cat:<28} | Success: {bc['passed']}/{bc['count']} ({bc['success_rate']}%) "
            f"-> {ac['passed']}/{ac['count']} ({ac['success_rate']}%) | "
            f"Completeness: {bc['avg_completeness']}% -> {ac['avg_completeness']}%"
        )

    print("\nPer-Case Summary:")
    for row in output_payload["per_case_comparison"]:
        b_tag = "PASS" if row["before_passed"] else "FAIL"
        a_tag = "PASS" if row["after_passed"] else "FAIL"
        print(
            f"  [{row['id']}] {row['category']:<26} | {b_tag} ({row['before_completeness']:>5.1f}%) "
            f"-> {a_tag} ({row['after_completeness']:>5.1f}%) | Tools: {row['before_tools']} -> {row['after_tools']}"
        )

    print(f"\nSaved detailed results to: {out_json}")


if __name__ == "__main__":
    main()
