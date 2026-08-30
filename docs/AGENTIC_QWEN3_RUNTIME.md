# Agentic Qwen3 / Ollama runtime (Gama)

## Before

```text
STT → FastIntentRouter (yes/no/repeat keywords)
    → heuristic extract + optional LLM
    → finance (single amount×count — broke multi-leg)
    → plan_next templates
    → NLG optional
→ TTS
Model: qwen2.5:7b @ :11435
```

## After

```text
STT → mechanical FastIntent only (empty/control)
    → LanguageAgent (Qwen3 14B / Ollama): understand + optional critic
    → deterministic finance Σ(amount×count) + debit_legs
    → plan_next as policy/slot validator
    → LanguageAgent.speak + response validator
→ TTS
```

## Env (centralized)

```env
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11435
OLLAMA_MODEL=qwen3:14b
LLM_BASE_URL=http://127.0.0.1:11435
LLM_MODEL=qwen3:14b
LANGUAGE_AGENT_MODE=agentic
NLG_USE_LLM=true
SEMANTIC_AGENT_ENABLED=true
EXTRACTION_CRITIC_ENABLED=true
```

`Settings.resolved_llm_model` / `resolved_llm_base_url` are the only resolution points.

## Heuristics

| Removed as primary intelligence | Retained as safety / offline |
|--------------------------------|------------------------------|
| FastIntent yes/no/correct/repeat in agentic | Empty input, transport |
| Keyword semantic merge-wins | OTP/PIN/injection guards |
| Template-led NLG | Template draft if Ollama down |
| Collapsed amount×count from LLM | `parse_debit_legs` + `apply_financial_semantics` totals |
| Phrase-specific patches | Schema validation, tool allowlist |

## Critic

1. Deterministic: multi-leg transcript vs collapsed patch → invalid → repair legs
2. Optional LLM critic when financial risk / low confidence
