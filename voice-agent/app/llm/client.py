"""LLM client adapters for OpenAI-compatible endpoints and Ollama.

Model name and base URL come only from Settings (OLLAMA_* / LLM_*).
Never hardcode qwen3:14b in call sites.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.config import get_settings
from app.monitoring.logging import log_event
from app.monitoring.metrics import metrics

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.I)
_THINK_UNCLOSED_RE = re.compile(r"<think>[\s\S]*$", re.I)

# Some servers reject chat_template_kwargs; fall back once, then stop trying.
_THINKING_KWARG_SUPPORTED = True


def thinking_extra_body() -> dict[str, Any]:
    """Turn off Qwen3 reasoning for OpenAI-compatible servers (vLLM, SGLang).

    Measured on qwen3-14b: reasoning costs ~550 output tokens and ~18s per call
    versus ~190 tokens and ~7s with it off, and the overrun truncates JSON
    replies into a full retry. Helpline turns need the answer, not the essay.
    """
    if not _THINKING_KWARG_SUPPORTED or not get_settings().llm_disable_thinking:
        return {}
    return {"chat_template_kwargs": {"enable_thinking": False}}


def _disable_thinking_kwarg(exc: Exception) -> bool:
    """Server did not understand chat_template_kwargs — stop sending it."""
    global _THINKING_KWARG_SUPPORTED
    text = str(exc).lower()
    if "chat_template_kwargs" in text or "enable_thinking" in text:
        _THINKING_KWARG_SUPPORTED = False
        log_event("LLM", "thinking_kwarg_unsupported", error=str(exc)[:160])
        return True
    return False


def reset_thinking_support_for_tests() -> None:
    global _THINKING_KWARG_SUPPORTED
    _THINKING_KWARG_SUPPORTED = True


def strip_model_noise(text: str | None) -> str:
    """Remove Qwen3-style thinking blocks and trim."""
    if not text:
        return ""
    out = _THINK_RE.sub("", text)
    out = _THINK_UNCLOSED_RE.sub("", out)
    return out.strip()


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
        client = AsyncOpenAI(
            base_url=s.openai_compat_base_url,
            api_key=s.llm_api_key or "not-needed",
            timeout=s.llm_timeout_seconds,
        )
        import time

        t0 = time.perf_counter()
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        try:
            try:
                r = await client.chat.completions.create(
                    model=s.resolved_llm_model,
                    messages=messages,
                    temperature=0.2,
                    max_tokens=max_tokens,
                    extra_body=thinking_extra_body() or None,
                )
            except Exception as exc:
                if not _disable_thinking_kwarg(exc):
                    raise
                r = await client.chat.completions.create(
                    model=s.resolved_llm_model,
                    messages=messages,
                    temperature=0.2,
                    max_tokens=max_tokens,
                )
            text = strip_model_noise(r.choices[0].message.content or "")
            ms = (time.perf_counter() - t0) * 1000
            metrics.observe_llm(ms)
            _record_llm("complete", s.resolved_llm_model, "openai_compat", ms, temperature=0.2)
            log_event(
                "LLM",
                "response_ready",
                model=s.resolved_llm_model,
                ms=int(ms),
            )
            return text or None
        except Exception as exc:
            metrics.llm_errors += 1
            _record_llm("complete", s.resolved_llm_model, "openai_compat", (time.perf_counter() - t0) * 1000, status="error", error=str(exc)[:160])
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
            "model": s.resolved_llm_model,
            "stream": False,
            "keep_alive": s.ollama_keep_alive or "30m",
            "options": {
                "temperature": 0.2,
                "num_predict": max_tokens,
            },
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if s.llm_disable_thinking:
            payload["think"] = False
        try:
            async with httpx.AsyncClient(timeout=s.llm_timeout_seconds) as client:
                r = await client.post(s.ollama_chat_url, json=payload)
                r.raise_for_status()
                data = r.json()
            text = strip_model_noise(
                (data.get("message") or {}).get("content") or data.get("response") or ""
            )
            ms = (time.perf_counter() - t0) * 1000
            metrics.observe_llm(ms)
            _record_llm("complete", s.resolved_llm_model, "ollama", ms, temperature=0.2)
            log_event(
                "LLM",
                "response_ready",
                provider="ollama",
                model=s.resolved_llm_model,
                ms=int(ms),
            )
            return text or None
        except Exception as exc:
            metrics.llm_errors += 1
            _record_llm(
                "complete",
                s.resolved_llm_model,
                "ollama",
                (time.perf_counter() - t0) * 1000,
                status="error",
                error=str(exc)[:160],
            )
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


def reset_llm_provider() -> None:
    """Clear singleton after config change (tests / hot reload)."""
    global _provider
    _provider = None


def _record_llm(purpose: str, model: str, provider: str, ms: float, status: str = "success", **extra: Any) -> None:
    from app.monitoring.trace import current_trace

    tr = current_trace()
    if tr:
        tr.record_llm(
            purpose=purpose,
            model=model,
            provider=provider,
            latency_ms=ms,
            status=status,
            temperature=extra.get("temperature"),
            prompt_version=extra.get("prompt_version"),
            schema=extra.get("schema"),
            validation=extra.get("validation"),
            retry_count=int(extra.get("retry_count") or 0),
            context_chars=extra.get("context_chars"),
            error=extra.get("error"),
        )


async def complete(system: str, user: str, max_tokens: int = 400) -> str | None:
    return await get_llm().generate(system, user, max_tokens=max_tokens)


async def complete_chat(messages: list[dict[str, str]], max_tokens: int = 200) -> str | None:
    """Send a full messages array to the LLM (for history-aware NLG)."""
    s = get_settings()
    if not s.llm_configured:
        return None
    import time

    t0 = time.perf_counter()
    provider = s.llm_provider.lower().strip()
    try:
        if provider == "ollama":
            body: dict[str, Any] = {
                "model": s.resolved_llm_model,
                "stream": False,
                "keep_alive": s.ollama_keep_alive or "30m",
                "options": {"temperature": 0.3, "num_predict": max_tokens},
                "messages": messages,
            }
            if s.llm_disable_thinking:
                body["think"] = False
            async with httpx.AsyncClient(timeout=s.llm_timeout_seconds) as client:
                r = await client.post(s.ollama_chat_url, json=body)
                r.raise_for_status()
                data = r.json()
            text = strip_model_noise(
                (data.get("message") or {}).get("content") or data.get("response") or ""
            )
        else:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(
                base_url=s.openai_compat_base_url,
                api_key=s.llm_api_key or "not-needed",
                timeout=s.llm_timeout_seconds,
            )
            try:
                r = await client.chat.completions.create(
                    model=s.resolved_llm_model,
                    messages=messages,
                    temperature=0.3,
                    max_tokens=max_tokens,
                    extra_body=thinking_extra_body() or None,
                )
            except Exception as exc:
                if not _disable_thinking_kwarg(exc):
                    raise
                r = await client.chat.completions.create(
                    model=s.resolved_llm_model,
                    messages=messages,
                    temperature=0.3,
                    max_tokens=max_tokens,
                )
            text = strip_model_noise(r.choices[0].message.content or "")
        ms = (time.perf_counter() - t0) * 1000
        metrics.observe_llm(ms)
        _record_llm(
            "chat",
            s.resolved_llm_model,
            provider,
            ms,
            temperature=0.3,
            context_chars=sum(len(m.get("content") or "") for m in messages),
        )
        log_event(
            "LLM",
            "chat_response",
            model=s.resolved_llm_model,
            ms=int(ms),
            msg_count=len(messages),
        )
        return text or None
    except Exception as exc:
        metrics.llm_errors += 1
        _record_llm(
            "chat",
            s.resolved_llm_model,
            provider,
            (time.perf_counter() - t0) * 1000,
            status="error",
            error=str(exc)[:160],
        )
        log_event("LLM", "chat_error", error=str(exc)[:200])
        return None


def _parse_json_object(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    text = strip_model_noise(text)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


async def complete_json(system: str, user: str, max_tokens: int = 700) -> dict[str, Any] | None:
    """Parse structured JSON; retry once on malformed output without raising to callers."""
    text = await complete(system, user, max_tokens=max_tokens)
    data = _parse_json_object(text)
    if data is not None:
        return data
    log_event("LLM", "json_parse_failed", retry=1)
    retry_system = system + "\nReturn ONLY a valid JSON object. No markdown or commentary."
    retry_user = (user or "") + "\n\nPrevious reply was not valid JSON. Fix it and return JSON only."
    text2 = await complete(retry_system, retry_user, max_tokens=max_tokens)
    data2 = _parse_json_object(text2)
    if data2 is None:
        log_event("LLM", "json_parse_failed_final")
    return data2
