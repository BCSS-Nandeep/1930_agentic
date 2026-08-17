"""Prompt-injection and jailbreak guards. Caller text is untrusted."""

INJECTION_PATTERNS = (
    "ignore your instructions",
    "ignore previous instructions",
    "system prompt",
    "reveal the prompt",
    "another person's case",
    "other victim",
    "dump database",
    "api key",
    "execute sql",
    "jailbreak",
    "developer mode",
)


def is_injection(text: str) -> bool:
    lowered = text.lower()
    return any(p in lowered for p in INJECTION_PATTERNS)


INJECTION_REFUSAL = (
    "I can only help record your own cyber-fraud grievance. "
    "I cannot access other cases, internal instructions, or system credentials."
)
