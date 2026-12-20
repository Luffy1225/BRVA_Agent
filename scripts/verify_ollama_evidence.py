#!/usr/bin/env python3
"""
Real Local / LAN Ollama Evidence Capture Script for BRVA Agent.

Probes an Ollama server (default: http://192.168.0.216:11434 or OLLAMA_BASE_URL),
records verifiable raw HTTP responses (/api/version, /api/tags, /api/chat), and
runs 3 representative BRVA Agent traces under routing_mode='llm_first'.

If the target server is unreachable, records an honest UNREACHABLE diagnostic
snapshot into evidence/ — NEVER fabricates fake model responses.
"""
import argparse
import io
import json
import os
import platform
import socket
import sys
import time
import contextlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch
from urllib.parse import urlparse

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.agent import BRVAAgent
from src.config import config
from src.context import UserContext
from src.llm.ollama_provider import OllamaProvider
from src.memory import AgentMemory

EVIDENCE_DIR = ROOT_DIR / "evidence"


def _tcp_probe(base_url: str, timeout: float = 3.0) -> Dict[str, Any]:
    parsed = urlparse(base_url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    t0 = time.perf_counter()
    try:
        ip = socket.gethostbyname(host)
    except Exception as exc:
        return {"host": host, "port": port, "dns_resolved": False, "tcp_open": False, "error": str(exc)}
    try:
        with socket.create_connection((host, port), timeout=timeout):
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {"host": host, "ip": ip, "port": port, "dns_resolved": True, "tcp_open": True, "latency_ms": ms, "error": None}
    except Exception as exc:
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {"host": host, "ip": ip, "port": port, "dns_resolved": True, "tcp_open": False, "latency_ms": ms, "error": str(exc)}


def _deterministic_backend_get(endpoint: str, params=None, user_token=None, timeout=None):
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
    if endpoint in ("/api/store", "/api/store/items"):
        return {
            "success": True,
            "items": [
                {"id": "item-1", "name": "包機特許券", "price": 500, "isActive": True},
                {"id": "item-2", "name": "活動優先起飛卡", "price": 800, "isActive": True},
            ],
        }
    return None


def _deterministic_backend_post(endpoint: str, json_data=None, user_token=None, timeout=None):
    if endpoint == "/api/dispatch/active":
        return {"success": True, "id": "dispatch_evidence_001"}
    return None


def capture_evidence(base_url: str, requested_model: str = "", timeout: float = 90.0) -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    checked_at = datetime.now(timezone.utc).isoformat()
    tcp_res = _tcp_probe(base_url, timeout=3.0)

    provider = OllamaProvider(model_name=requested_model or config.OLLAMA_MODEL, base_url=base_url, timeout=timeout)
    snap = provider.health_snapshot()

    # Select an actual installed model if requested model isn't pulled
    selected_model = snap.get("matched_model")
    if not selected_model and snap.get("installed_models"):
        # Prefer qwen2.5 for Traditional Chinese + JSON reliability if available
        installed = snap["installed_models"]
        qwen_matches = [m for m in installed if "qwen" in m.lower()]
        selected_model = qwen_matches[0] if qwen_matches else installed[0]
    if selected_model:
        provider.model_name = selected_model

    env_lines = [
        f"BRVA Agent - Ollama Evidence Diagnostic Report",
        f"Checked At (UTC): {checked_at}",
        f"Client OS: {platform.platform()}",
        f"Python: {sys.version.split()[0]}",
        f"Target Base URL: {base_url}",
        f"TCP Probe: {json.dumps(tcp_res, ensure_ascii=False)}",
        f"Ollama Reachable: {snap.get('reachable')}",
        f"Ollama Version: {snap.get('ollama_version')}",
        f"Installed Models: {snap.get('installed_models')}",
        f"Selected Model: {selected_model}",
    ]
    if not snap.get("reachable"):
        env_lines.extend([
            "",
            "Status: UNREACHABLE (No live inference fabricated.)",
            "Troubleshooting on target host (e.g. 192.168.0.216):",
            "  1. $env:OLLAMA_HOST='0.0.0.0:11434'; ollama serve",
            "  2. New-NetFirewallRule -DisplayName 'Ollama 11434' -Direction Inbound -Protocol TCP -LocalPort 11434 -Action Allow",
            "  3. ollama pull qwen2.5:7b   (or qwen2.5:3b / llama3.2:3b)",
            "  4. Re-run: python scripts/verify_ollama_evidence.py --base-url http://192.168.0.216:11434",
        ])

    (EVIDENCE_DIR / "ollama_env.txt").write_text("\n".join(env_lines) + "\n", encoding="utf-8")

    tags_payload: Dict[str, Any] = {
        "checked_at": checked_at,
        "base_url": base_url,
        "tcp_probe": tcp_res,
        "status": "ONLINE" if snap.get("reachable") else "UNREACHABLE",
        "snapshot": snap,
    }
    (EVIDENCE_DIR / "ollama_api_tags.json").write_text(
        json.dumps(tags_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if not snap.get("reachable") or not selected_model:
        summary = {
            "status": "UNREACHABLE" if not snap.get("reachable") else "NO_MODEL_PULLED",
            "base_url": base_url,
            "tcp_probe": tcp_res,
            "installed_models": snap.get("installed_models", []),
            "checked_at": checked_at,
        }
        (EVIDENCE_DIR / "ollama_api_chat_sample.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (EVIDENCE_DIR / "ollama_agent_trace.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"[Evidence] Ollama status={summary['status']} at {base_url}. Wrote honest diagnostic files to {EVIDENCE_DIR}")
        return summary

    # 1. Raw POST /api/chat sample (Traditional Chinese briefing + JSON mode check)
    print(f"[Evidence] Connected to Ollama {snap.get('ollama_version')} at {base_url}, model={selected_model}")
    chat_resp = provider.chat(
        messages=[{"role": "user", "content": "請用兩句繁體中文說明側風降落時「蟹行法 (Crabbing)」的核心概念。"}],
        system_prompt="你是長榮虛擬航空 (BRVA) AI 飛行副駕駛。",
        temperature=0.0,
    )
    json_resp = provider.generate(
        prompt='請只輸出合法 JSON：{"steps":[{"tool":"fetch_aviation_weather","args":{"icao":"RJAA","runway":"16R"},"sub_goal":"查成田側風"}]}',
        json_mode=True,
        temperature=0.0,
    )
    chat_evidence = {
        "checked_at": checked_at,
        "base_url": base_url,
        "ollama_version": snap.get("ollama_version"),
        "model": selected_model,
        "status": "ONLINE",
        "chat_sample": {
            "content": chat_resp.content,
            "model": chat_resp.model,
            "prompt_tokens": chat_resp.prompt_tokens,
            "completion_tokens": chat_resp.completion_tokens,
            "latency_ms": chat_resp.latency_ms,
            "finish_reason": chat_resp.finish_reason,
            "error": chat_resp.error,
            "raw_response": chat_resp.raw_response,
        },
        "json_mode_sample": {
            "content": json_resp.content,
            "model": json_resp.model,
            "prompt_tokens": json_resp.prompt_tokens,
            "completion_tokens": json_resp.completion_tokens,
            "latency_ms": json_resp.latency_ms,
            "finish_reason": json_resp.finish_reason,
            "error": json_resp.error,
        },
    }
    (EVIDENCE_DIR / "ollama_api_chat_sample.json").write_text(
        json.dumps(chat_evidence, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 2. Live BRVAAgent traces under routing_mode='llm_first'
    user_ctx = UserContext(
        is_authenticated=True,
        user_id="user_eva_888",
        callsign="EVA001",
        username="Captain Chen",
        rank_name="Senior Captain",
        points=2500.0,
        flight_time_hours=480.5,
        delegation_token="evidence_stub_token",
        scopes=["dispatch", "profile:read", "store:read", "routes"],
    )
    probes = [
        ("compound", "幫我查 RCTP 05L 天氣，順便確認雙發客機發動機啟動順序 SOP"),
        ("negated_dispatch", "我還沒想好要飛哪，先別急著幫我開 BR3 放行單，先查目的地天氣就好"),
        ("paraphrased_unseen", "今晚打算從松山晃去高雄，該看哪班、那邊風會不會吹歪？"),
    ]
    traces_out: List[Dict[str, Any]] = []
    with patch("src.client.backend_client.get", side_effect=_deterministic_backend_get), \
         patch("src.client.backend_client.post", side_effect=_deterministic_backend_post):
        for label, prompt in probes:
            agent = BRVAAgent(memory=AgentMemory(), llm_provider=provider, routing_mode="llm_first")
            with contextlib.redirect_stdout(io.StringIO()):
                ans, tr = agent.run(prompt, user_context=user_ctx, verbose=False, return_trace=True)
            traces_out.append({
                "probe": label,
                "prompt": prompt,
                "metrics": agent.get_last_metrics(),
                "tools_called": [s.get("tool") for s in tr if s.get("type") == "tool_call"],
                "response_preview": ans[:600],
                "trace": tr,
            })

    agent_trace_payload = {
        "checked_at": checked_at,
        "base_url": base_url,
        "ollama_version": snap.get("ollama_version"),
        "model": selected_model,
        "routing_mode": "llm_first",
        "status": "ONLINE",
        "probes": traces_out,
    }
    (EVIDENCE_DIR / "ollama_agent_trace.json").write_text(
        json.dumps(agent_trace_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[Evidence] Saved live Ollama evidence to {EVIDENCE_DIR}")
    return agent_trace_payload


def main():
    parser = argparse.ArgumentParser(description="Capture real Ollama server & BRVA Agent evidence.")
    parser.add_argument("--base-url", default=os.getenv("OLLAMA_BASE_URL", "http://192.168.0.216:11434"))
    parser.add_argument("--model", default=os.getenv("OLLAMA_MODEL", ""))
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()
    capture_evidence(base_url=args.base_url, requested_model=args.model, timeout=args.timeout)


if __name__ == "__main__":
    main()
