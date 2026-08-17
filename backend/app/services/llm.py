from __future__ import annotations

import json
import os
from typing import Any

from openai import OpenAI

from app.config import get_settings

SYSTEM = (
    "You assist a cyber-fraud grievance workflow. "
    "Never freeze accounts, never promise recovery, never reveal other cases, "
    "never invent transaction IDs, and never ask for OTP, PIN, CVV or passwords."
)


def llm_client() -> OpenAI | None:
    s = get_settings()
    if not s.openai_compat_base_url:
        return None
    return OpenAI(
        base_url=s.openai_compat_base_url,
        api_key=s.llm_api_key or "ollama",
        timeout=s.llm_timeout_seconds,
    )


def ping() -> dict[str, Any]:
    s = get_settings()
    host = (s.ollama_host or s.llm_base_url or "").rstrip("/")
    if host.endswith("/v1"):
        host = host[:-3]
    if not host:
        return {"ok": False, "error": "LLM not configured", "model": s.resolved_llm_model}
    try:
        import httpx

        r = httpx.get(host + "/api/tags", timeout=8.0)
        r.raise_for_status()
        names = [m.get("name") for m in r.json().get("models", [])]
        model = s.resolved_llm_model
        present = any(model == n or n.startswith(model.split(":")[0]) for n in names)
        return {
            "ok": present,
            "model": model,
            "base_url": s.openai_compat_base_url,
            "models": names,
            "error": None if present else f"model {model} not listed on Ollama",
        }
    except Exception as exc:
        return {
            "ok": False,
            "model": s.resolved_llm_model,
            "base_url": s.openai_compat_base_url,
            "error": str(exc),
        }


def complete(prompt: str, max_tokens: int = 400) -> str | None:
    client = llm_client()
    if client is None:
        return None
    s = get_settings()
    try:
        r = client.chat.completions.create(
            model=s.resolved_llm_model,
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=max_tokens,
        )
        return (r.choices[0].message.content or "").strip() or None
    except Exception:
        return None


def generate_case_summary(payload: dict, case_number: str) -> str:
    prompt = (
        "Write a short officer-facing preliminary summary (max 80 words). "
        "Start with: Preliminary AI summary (not an official finding). "
        "Do not promise recovery. Facts:\n"
        + json.dumps(
            {
                "case_number": case_number,
                "fraud_type": payload.get("fraud_type"),
                "amount": payload.get("amount"),
                "bank": payload.get("bank"),
                "transaction_time": payload.get("transaction_time"),
                "utr": payload.get("utr") or payload.get("transaction_id"),
                "how_happened": payload.get("how_happened") or payload.get("description"),
                "name": payload.get("name"),
                "language": payload.get("language"),
            },
            ensure_ascii=False,
        )
    )
    if os.environ.get("PYTEST_CURRENT_TEST"):
        text = None
    else:
        text = complete(prompt, max_tokens=220)
    if text:
        return text
    amount = payload.get("amount")
    amt = f"Rs {amount:,.0f}" if isinstance(amount, (int, float)) else "an unspecified amount"
    return (
        f"Preliminary AI summary (not an official finding). Case {case_number}: "
        f"reported {payload.get('fraud_type', 'OTHER')} involving {amt}. "
        f"Bank/app: {payload.get('bank') or 'not provided'}. "
        f"Time: {payload.get('transaction_time') or 'not provided'}. "
        f"UTR/Txn: {payload.get('utr') or payload.get('transaction_id') or 'not provided'}. "
        f"How it happened: {payload.get('how_happened') or payload.get('description') or 'see transcript'}. "
        f"Recovery of funds is not confirmed by this system."
    )
