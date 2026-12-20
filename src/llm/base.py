from abc import ABC, abstractmethod
from typing import List, Dict, Optional, Any
from pydantic import BaseModel, Field

class LLMResponse(BaseModel):
    """Unified response object returned by all LLM providers."""
    content: str = Field(..., description="The generated textual content")
    model: str = Field(..., description="The model name that generated the response")
    provider: str = Field(..., description="Name of the provider, e.g. ollama, gemini, offline")
    raw_response: Optional[Any] = Field(None, description="Optional raw backend payload")
    prompt_tokens: Optional[int] = Field(None, description="Input/prompt token count if reported by provider")
    completion_tokens: Optional[int] = Field(None, description="Output/completion token count if reported by provider")
    latency_ms: Optional[float] = Field(None, description="Inference wall-clock or provider-reported latency in ms")
    finish_reason: Optional[str] = Field(None, description="Provider completion/stop reason")
    error: Optional[str] = Field(None, description="Structured error message when call failed")

class BaseLLMProvider(ABC):
    """
    Abstract Base Class for LLM Providers.
    Decouples AeroAgent from vendor-specific LLM implementations.
    """

    def __init__(self, model_name: str, **kwargs):
        self.model_name = model_name
        self.extra_kwargs = kwargs

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Returns the identifier of the provider (e.g. 'ollama', 'gemini', 'offline')."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """
        Health-checks whether the provider service/daemon is reachable and usable.
        Should never raise unhandled exceptions; returns False on connection failure.
        """
        pass

    def test_connection(self) -> tuple[bool, str]:
        """
        Tests connectivity and credential validity.
        Returns (is_success, status_description).
        """
        if self.is_available():
            return True, f"{self.provider_name.upper()} 核心運作正常 ({self.model_name})"
        return False, f"{self.provider_name.upper()} 服務不可用或連線失敗"

    def health_snapshot(self) -> Dict[str, Any]:
        """Returns a structured diagnostic snapshot suitable for evidence logging and UI display."""
        ok, msg = self.test_connection()
        return {
            "provider": self.provider_name,
            "configured_model": self.model_name,
            "reachable": ok,
            "status_message": msg,
        }

    @abstractmethod
    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        json_mode: bool = False,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """
        Single-turn generation from a prompt string and an optional system instruction.
        """
        pass

    @abstractmethod
    def chat(
        self,
        messages: List[Dict[str, str]],
        system_prompt: Optional[str] = None,
        json_mode: bool = False,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        """
        Multi-turn chat completion from a list of message dicts (e.g. [{'role': 'user', 'content': '...'}]).
        """
        pass
