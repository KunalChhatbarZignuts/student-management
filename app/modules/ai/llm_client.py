"""Unified, provider-agnostic LLM client (OpenAI, Gemini, Ollama) via httpx."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def is_llm_configured() -> bool:
    """Return True if LLM_ENABLED is true and required credentials/provider are present."""
    if not settings.LLM_ENABLED:
        return False
    provider = settings.LLM_PROVIDER.lower().strip()
    if provider == "ollama":
        return True
    return bool(settings.LLM_API_KEY.strip())


def generate_completion(
    messages: list[dict[str, str]],
    *,
    system_prompt: str | None = None,
    max_tokens: int = 512,
    temperature: float = 0.7,
) -> str | None:
    """Call the configured LLM provider and return the text reply, or None on fallback."""
    if not is_llm_configured():
        return None

    provider = settings.LLM_PROVIDER.lower().strip()
    timeout = settings.LLM_TIMEOUT_SECONDS

    try:
        if provider == "openai":
            return _call_openai(messages, system_prompt, max_tokens, temperature, timeout)
        if provider == "gemini":
            return _call_gemini(messages, system_prompt, max_tokens, temperature, timeout)
        if provider == "ollama":
            return _call_ollama(messages, system_prompt, max_tokens, temperature, timeout)
        logger.warning("Unsupported LLM_PROVIDER: %s", provider)
        return None
    except Exception as exc:
        logger.warning("LLM call failed (%s); falling back to deterministic mode: %s", provider, exc)
        return None


def _call_openai(
    messages: list[dict[str, str]],
    system_prompt: str | None,
    max_tokens: int,
    temperature: float,
    timeout: float,
) -> str | None:
    base_url = (settings.LLM_BASE_URL or "https://api.openai.com/v1").rstrip("/")
    payload_messages = list(messages)
    if system_prompt:
        payload_messages = [{"role": "system", "content": system_prompt}, *payload_messages]

    resp = httpx.post(
        f"{base_url}/chat/completions",
        headers={
            "Authorization": f"Bearer {settings.LLM_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": settings.LLM_MODEL,
            "messages": payload_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    return data["choices"][0]["message"]["content"]


def _call_gemini(
    messages: list[dict[str, str]],
    system_prompt: str | None,
    max_tokens: int,
    temperature: float,
    timeout: float,
) -> str | None:
    base_url = (settings.LLM_BASE_URL or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    contents = [
        {
            "role": "model" if m["role"] == "assistant" else "user",
            "parts": [{"text": m["content"]}],
        }
        for m in messages
        if m["role"] != "system"
    ]
    body: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "maxOutputTokens": max_tokens,
            "temperature": temperature,
        },
    }
    if system_prompt:
        body["systemInstruction"] = {"parts": [{"text": system_prompt}]}

    resp = httpx.post(
        f"{base_url}/models/{settings.LLM_MODEL}:generateContent",
        params={"key": settings.LLM_API_KEY},
        headers={"Content-Type": "application/json"},
        json=body,
        timeout=timeout,
    )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _call_ollama(
    messages: list[dict[str, str]],
    system_prompt: str | None,
    max_tokens: int,
    temperature: float,
    timeout: float,
) -> str | None:
    base_url = (settings.LLM_BASE_URL or "http://localhost:11434").rstrip("/")
    payload_messages = list(messages)
    if system_prompt:
        payload_messages = [{"role": "system", "content": system_prompt}, *payload_messages]

    resp = httpx.post(
        f"{base_url}/api/chat",
        headers={"Content-Type": "application/json"},
        json={
            "model": settings.LLM_MODEL,
            "messages": payload_messages,
            "stream": False,
            "options": {
                "num_predict": max_tokens,
                "temperature": temperature,
            },
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    return data["message"]["content"]
