import logging
import time
from datetime import datetime, timezone
from typing import List, Dict, Optional, Any
import requests
from src.llm.base import BaseLLMProvider, LLMResponse

logger = logging.getLogger(__name__)


class OllamaProvider(BaseLLMProvider):
    """
    Local / LAN LLM Provider for Ollama (e.g. http://192.168.0.216:11434 or http://localhost:11434).
    Supports Llama 3.x, Qwen 2.5, DeepSeek-R1, Mistral, etc.
    Captures real token/duration telemetry and supports structured JSON output mode.
    """

    def __init__(
        self,
        model_name: str = "llama3",
        base_url: str = "http://localhost:11434",
        timeout: float = 60.0,
        **kwargs
    ):
        super().__init__(model_name=model_name, **kwargs)
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    @property
    def provider_name(self) -> str:
        return "ollama"

    @staticmethod
    def _match_model_name(target: str, installed: List[str]) -> Optional[str]:
        """Matches configured model name against installed tags (handles implicit ':latest')."""
        t = (target or "").strip()
        if not t or not installed:
            return None
        t_low = t.lower()
        for m in installed:
            if m.lower() == t_low:
                return m
        if ":" not in t_low:
            for m in installed:
                if m.lower() == f"{t_low}:latest":
                    return m
            for m in installed:
                if m.lower().startswith(f"{t_low}:"):
                    return m
        return None

    def is_available(self) -> bool:
        """Pings Ollama daemon via GET /api/tags. Returns True iff HTTP 200."""
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=min(4.0, self.timeout))
            return resp.status_code == 200
        except Exception:
            return False

    def get_version(self) -> Optional[str]:
        """Queries GET /api/version to record the running Ollama engine version."""
        try:
            resp = requests.get(f"{self.base_url}/api/version", timeout=min(4.0, self.timeout))
            if resp.status_code == 200:
                return str(resp.json().get("version", "")) or None
        except Exception:
            pass
        return None

    def list_local_models(self) -> List[str]:
        """Returns list of models currently pulled in the target Ollama instance."""
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=min(5.0, self.timeout))
            if resp.status_code == 200:
                data = resp.json()
                return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except Exception as e:
            logger.warning(f"[OllamaProvider] Failed to list models: {e}")
        return []

    def test_connection(self) -> tuple[bool, str]:
        """Validates connection to Ollama server, lists installed models, and verifies configured model."""
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=min(5.0, self.timeout))
            if resp.status_code == 200:
                models = [m.get("name", "") for m in resp.json().get("models", []) if m.get("name")]
                matched = self._match_model_name(self.model_name, models)
                model_preview = ", ".join(models[:5]) if models else "無"
                if matched:
                    return True, f"連線成功 ({self.base_url}，已就緒模型: {matched}，共 {len(models)} 個)"
                if models:
                    return (
                        False,
                        f"主機可達 ({self.base_url})，但找不到模型 '{self.model_name}'（已安裝: {model_preview}）"
                        f"。請執行 `ollama pull {self.model_name}` 或切換已安裝模型。",
                    )
                return False, f"主機可達 ({self.base_url})，但尚未拉取任何模型（請執行 `ollama pull {self.model_name}`）"
            return False, f"Ollama 回應異常 (HTTP {resp.status_code})"
        except Exception as e:
            return False, f"無法連線主機 ({self.base_url}): {e}"

    def health_snapshot(self) -> Dict[str, Any]:
        """Structured diagnostic snapshot for live evidence capture and UI diagnostics."""
        checked_at = datetime.now(timezone.utc).isoformat()
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=min(5.0, self.timeout))
            if resp.status_code != 200:
                return {
                    "provider": self.provider_name,
                    "base_url": self.base_url,
                    "reachable": False,
                    "ollama_version": None,
                    "configured_model": self.model_name,
                    "matched_model": None,
                    "model_present": False,
                    "installed_models": [],
                    "http_status": resp.status_code,
                    "error": f"HTTP {resp.status_code}: {resp.text[:200]}",
                    "checked_at": checked_at,
                }
            raw_models = resp.json().get("models", [])
            model_names = [m.get("name", "") for m in raw_models if m.get("name")]
            matched = self._match_model_name(self.model_name, model_names)
            return {
                "provider": self.provider_name,
                "base_url": self.base_url,
                "reachable": True,
                "ollama_version": self.get_version(),
                "configured_model": self.model_name,
                "matched_model": matched,
                "model_present": matched is not None,
                "installed_models": model_names,
                "models_detail": raw_models,
                "http_status": 200,
                "error": None,
                "checked_at": checked_at,
            }
        except Exception as e:
            return {
                "provider": self.provider_name,
                "base_url": self.base_url,
                "reachable": False,
                "ollama_version": None,
                "configured_model": self.model_name,
                "matched_model": None,
                "model_present": False,
                "installed_models": [],
                "http_status": None,
                "error": str(e),
                "checked_at": checked_at,
            }

    @staticmethod
    def _extract_telemetry(data: Dict[str, Any], wall_ms: float) -> Dict[str, Any]:
        total_dur_ns = data.get("total_duration")
        latency_ms = (float(total_dur_ns) / 1e6) if isinstance(total_dur_ns, (int, float)) and total_dur_ns > 0 else wall_ms
        prompt_tokens = data.get("prompt_eval_count")
        completion_tokens = data.get("eval_count")
        finish_reason = data.get("done_reason") or ("stop" if data.get("done") is True else None)
        return {
            "prompt_tokens": int(prompt_tokens) if isinstance(prompt_tokens, (int, float)) else None,
            "completion_tokens": int(completion_tokens) if isinstance(completion_tokens, (int, float)) else None,
            "latency_ms": round(float(latency_ms), 2),
            "finish_reason": str(finish_reason) if finish_reason else None,
        }

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        json_mode: bool = False,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """Calls Ollama /api/generate endpoint with optional JSON mode and telemetry extraction."""
        payload: Dict[str, Any] = {
            "model": self.model_name,
            "prompt": prompt,
            "stream": False,
        }
        if system_prompt:
            payload["system"] = system_prompt
        if json_mode:
            payload["format"] = "json"
        if temperature is not None:
            payload["options"] = {"temperature": float(temperature)}

        t0 = time.perf_counter()
        try:
            resp = requests.post(
                f"{self.base_url}/api/generate",
                json=payload,
                timeout=self.timeout,
            )
            wall_ms = (time.perf_counter() - t0) * 1000.0
            if resp.status_code == 200:
                data = resp.json()
                content = data.get("response", "").strip()
                tel = self._extract_telemetry(data, wall_ms)
                return LLMResponse(
                    content=content,
                    model=data.get("model") or self.model_name,
                    provider=self.provider_name,
                    raw_response=data,
                    **tel,
                )
            err_msg = f"Ollama HTTP {resp.status_code}: {resp.text}"
            logger.error(f"[OllamaProvider] {err_msg}")
            return LLMResponse(
                content=f"⚠️ 本地 Ollama 呼叫失敗 ({err_msg})",
                model=self.model_name,
                provider=self.provider_name,
                raw_response=resp.text,
                latency_ms=round(wall_ms, 2),
                error=err_msg,
            )
        except Exception as e:
            wall_ms = (time.perf_counter() - t0) * 1000.0
            logger.error(f"[OllamaProvider] Connection error: {e}")
            return LLMResponse(
                content=f"⚠️ 無法連線至本地 Ollama 服務 ({self.base_url})。請確認 `ollama serve` 已啟動且 OLLAMA_HOST 允許區網連線。",
                model=self.model_name,
                provider=self.provider_name,
                latency_ms=round(wall_ms, 2),
                error=str(e),
            )

    def chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        json_mode: bool = False,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """Calls Ollama /api/chat endpoint with optional JSON mode and telemetry extraction."""
        formatted_messages = []
        if system_prompt:
            formatted_messages.append({"role": "system", "content": system_prompt})
        formatted_messages.extend(messages)

        payload: Dict[str, Any] = {
            "model": self.model_name,
            "messages": formatted_messages,
            "stream": False,
        }
        if json_mode:
            payload["format"] = "json"
        if temperature is not None:
            payload["options"] = {"temperature": float(temperature)}

        t0 = time.perf_counter()
        try:
            resp = requests.post(
                f"{self.base_url}/api/chat",
                json=payload,
                timeout=self.timeout,
            )
            wall_ms = (time.perf_counter() - t0) * 1000.0
            if resp.status_code == 200:
                data = resp.json()
                msg = data.get("message", {})
                content = msg.get("content", "").strip()
                tel = self._extract_telemetry(data, wall_ms)
                return LLMResponse(
                    content=content,
                    model=data.get("model") or self.model_name,
                    provider=self.provider_name,
                    raw_response=data,
                    **tel,
                )
            err_msg = f"Ollama HTTP {resp.status_code}: {resp.text}"
            logger.error(f"[OllamaProvider] {err_msg}")
            return LLMResponse(
                content=f"⚠️ 本地 Ollama 呼叫失敗 ({err_msg})",
                model=self.model_name,
                provider=self.provider_name,
                raw_response=resp.text,
                latency_ms=round(wall_ms, 2),
                error=err_msg,
            )
        except Exception as e:
            wall_ms = (time.perf_counter() - t0) * 1000.0
            logger.error(f"[OllamaProvider] Connection error: {e}")
            return LLMResponse(
                content=f"⚠️ 無法連線至本地 Ollama 服務 ({self.base_url})。請確認 `ollama serve` 已啟動且 OLLAMA_HOST 允許區網連線。",
                model=self.model_name,
                provider=self.provider_name,
                latency_ms=round(wall_ms, 2),
                error=str(e),
            )
