"""LLM clients with unified interface.

Supports OpenAI-compatible APIs (Kimi/Moonshot/Local) and Anthropic Claude,
plus a mock client for offline testing.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests
from pydantic import SecretStr


@dataclass
class LLMResponse:
    """Standardized LLM response."""

    content: str
    model: str
    usage: Dict[str, int]
    finish_reason: Optional[str] = None


class BaseLLMClient(ABC):
    """Abstract LLM client."""

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        timeout: int = 120,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.base_url = base_url
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

    @abstractmethod
    def generate(
        self,
        prompt: str,
        system: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResponse:
        """Generate a completion for the given prompt."""
        raise NotImplementedError

    def generate_json(
        self,
        prompt: str,
        system: Optional[str] = None,
        **kwargs: Any,
    ) -> Any:
        """Generate and parse the result as JSON."""
        import json

        response = self.generate(prompt, system=system, **kwargs)
        text = response.content.strip()
        # 去除 markdown 代码块标记
        if text.startswith("```json"):
            text = text[7:]
        elif text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        return json.loads(text.strip())


class OpenAILLMClient(BaseLLMClient):
    """OpenAI-compatible API client (works for Kimi, Moonshot, local models, etc.)."""

    DEFAULT_BASE_URL = "https://api.openai.com/v1"

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        timeout: int = 120,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key,
            base_url=base_url or self.DEFAULT_BASE_URL,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )

    def generate(
        self,
        prompt: str,
        system: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResponse:
        messages: List[Dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": kwargs.get("temperature", self.temperature),
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
        }

        response = requests.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=kwargs.get("timeout", self.timeout),
        )
        response.raise_for_status()
        data = response.json()

        choice = data["choices"][0]
        message = choice.get("message", {})
        content = message.get("content", "")
        usage = data.get("usage", {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})

        return LLMResponse(
            content=content,
            model=data.get("model", self.model),
            usage=usage,
            finish_reason=choice.get("finish_reason"),
        )


class AnthropicLLMClient(BaseLLMClient):
    """Anthropic Claude API client."""

    DEFAULT_BASE_URL = "https://api.anthropic.com/v1"

    def generate(
        self,
        prompt: str,
        system: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResponse:
        headers = {
            "x-api-key": self.api_key,
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": kwargs.get("max_tokens", self.max_tokens),
            "temperature": kwargs.get("temperature", self.temperature),
        }
        if system:
            payload["system"] = system

        response = requests.post(
            f"{self.base_url}/messages",
            headers=headers,
            json=payload,
            timeout=kwargs.get("timeout", self.timeout),
        )
        response.raise_for_status()
        data = response.json()

        content = ""
        for block in data.get("content", []):
            if block.get("type") == "text":
                content += block.get("text", "")

        usage = data.get("usage", {"input_tokens": 0, "output_tokens": 0})
        total = usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
        usage.setdefault("total_tokens", total)

        return LLMResponse(
            content=content,
            model=data.get("model", self.model),
            usage=usage,
            finish_reason=data.get("stop_reason"),
        )


class MockLLMClient(BaseLLMClient):
    """Mock LLM client for offline testing."""

    def __init__(
        self,
        model: str = "mock",
        api_key: str = "",
        base_url: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        timeout: int = 120,
        response: Optional[str] = None,
    ) -> None:
        super().__init__(model, api_key, base_url, temperature, max_tokens, timeout)
        self.response = response or "This is a mock response."

    def generate(
        self,
        prompt: str,
        system: Optional[str] = None,
        **kwargs: Any,
    ) -> LLMResponse:
        return LLMResponse(
            content=self.response,
            model=self.model,
            usage={"prompt_tokens": len(prompt), "completion_tokens": len(self.response), "total_tokens": len(prompt) + len(self.response)},
            finish_reason="stop",
        )


class LLMClientFactory:
    """Factory for creating LLM clients from config."""

    @staticmethod
    def from_config(config: Optional[Dict[str, Any]] = None) -> BaseLLMClient:
        cfg = config or {}
        provider = cfg.get("provider", "mock")
        model = cfg.get("model", "mock")
        api_key_raw = cfg.get("api_key", "")
        base_url = cfg.get("base_url")
        temperature = float(cfg.get("temperature", 0.3))
        max_tokens = int(cfg.get("max_tokens", 4096))
        mock_response = cfg.get("mock_response")

        api_key = api_key_raw
        if isinstance(api_key_raw, SecretStr):
            api_key = api_key_raw.get_secret_value() or ""

        if not api_key and provider != "mock":
            env_var = f"{provider.upper()}_API_KEY"
            api_key = os.getenv(env_var, os.getenv("PAPERMIND_LLM_API_KEY", ""))

        # DeepSeek uses the OpenAI-compatible endpoint by default.
        if provider == "deepseek" and not base_url:
            base_url = "https://api.deepseek.com/v1"

        if provider in ("kimi", "openai", "local", "deepseek"):
            return OpenAILLMClient(
                model=model,
                api_key=api_key,
                base_url=base_url,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        if provider == "anthropic":
            return AnthropicLLMClient(
                model=model,
                api_key=api_key,
                base_url=base_url,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        return MockLLMClient(
            model=model,
            response=mock_response,
            temperature=temperature,
            max_tokens=max_tokens,
        )
