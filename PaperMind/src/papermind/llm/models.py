"""Recommended model lists per LLM provider.

These lists are curated for common PaperMind use cases (Chinese/English research
writing, code generation, statistical review). Users are free to specify any
model string supported by their provider's API.
"""

from __future__ import annotations

from typing import Dict, List

RECOMMENDED_MODELS: Dict[str, List[str]] = {
    "deepseek": [
        "deepseek-v4-pro",
        "deepseek-v4-flash",
        "deepseek-chat",
        "deepseek-reasoner",
    ],
    "kimi": [
        "moonshot-v1-128k",
        "moonshot-v1-32k",
        "moonshot-v1-8k",
    ],
    "openai": [
        "gpt-4o",
        "gpt-4o-mini",
        "gpt-4-turbo",
        "gpt-3.5-turbo",
    ],
    "anthropic": [
        "claude-3-5-sonnet-20241022",
        "claude-3-5-haiku-20241022",
        "claude-3-opus-20240229",
    ],
    "local": [
        "local-model",
    ],
    "mock": [
        "mock",
    ],
}

DEFAULT_MODELS: Dict[str, str] = {
    "deepseek": "deepseek-chat",
    "kimi": "moonshot-v1-128k",
    "openai": "gpt-4o",
    "anthropic": "claude-3-5-sonnet-20241022",
    "local": "local-model",
    "mock": "mock",
}


def default_model(provider: str) -> str:
    """Return the recommended default model for a provider."""
    return DEFAULT_MODELS.get(provider, "mock")


def list_models(provider: str) -> List[str]:
    """Return recommended models for a provider."""
    return RECOMMENDED_MODELS.get(provider, [])
