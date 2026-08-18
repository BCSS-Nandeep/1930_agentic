"""LLM client adapters for OpenAI-compatible endpoints and Ollama."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.config import get_settings
from app.monitoring.logging import log_event
from app.monitoring.metrics import metrics


class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, system: str, user: str, max_tokens: int = 400) -> str | None:
        raise NotImplementedError


class OpenAILLMProvider(LLMProvider):
    async def generate(self, system: str, user: str, max_tokens: int = 400) -> str | None:
        s = get_settings()
        if not s.llm_configured:
            return None
        try:
            from openai import AsyncOpenAI
        except ImportError:
            return None
        client = AsyncOpenAI(base_url=s.openai_compat_base_url, api_key=s.llm_api_key or "not-needed", timeout=s.llm_timeout_seconds)
        import time

        t0 = time.perf_counter()
        try:
            r = await client.chat.completions.create(
                model=s.llm_model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=0.2,
                max_tokens=max_tokens,
            )
            text = (r.choices[0].message.content or "").strip()
            metrics.observe_llm((time.perf_counter() - t0) * 1000)
            log_event("LLM", "response_ready", ms=int((time.perf_counter() - t0) * 1000))
            return text or None
        except Exception as exc:
            metrics.llm_errors += 1
            log_event("LLM", "error", error=str(exc)[:200])
            return None


class OllamaLLMProvider(LLMProvider):
    async def generate(self, system: str, user: str, max_tokens: int = 400) -> str | None:
        s = get_settings()
        if not s.llm_configured:
            return None
        import time

        t0 = time.perf_counter()
        payload = {
            "model": s.llm_model,
            "stream": False,
            "options": {
                "temperature": 0.2,
                "num_predict": max_tokens,
            },
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=s.llm_timeout_seconds) as client:
                r = await client.post(s.ollama_chat_url, json=payload)
                r.raise_for_status()
                data = r.json()
            text = (
                (data.get("message") or {}).get("content")
                or data.get("response")
                or ""
            ).strip()
            metrics.observe_llm((time.perf_counter() - t0) * 1000)
            log_event("LLM", "response_ready", provider="ollama", ms=int((time.perf_counter() - t0) * 1000))
            return text or None
        except Exception as exc:
            metrics.llm_errors += 1
            log_event("LLM", "error", provider="ollama", error=str(exc)[:200])
            return None


_provider: LLMProvider | None = None


def get_llm() -> LLMProvider:
    global _provider
    if _provider is None:
        provider = get_settings().llm_provider.lower().strip()
        if provider == "ollama":
            _provider = OllamaLLMProvider()
        else:
            _provider = OpenAILLMProvider()
    return _provider


async def complete(system: str, user: str, max_tokens: int = 400) -> str | None:
    return await get_llm().generate(system, user, max_tokens=max_tokens)


async def complete_json(system: str, user: str) -> dict[str, Any] | None:
    text = await complete(system, user, max_tokens=500)
    if not text:
        return None
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None
