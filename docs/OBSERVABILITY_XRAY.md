# Architecture X-ray (observability)

## Logging architecture

Central module: `voice-agent/app/monitoring/trace.py`

- `TurnTrace` + `StageEvent` correlated by `trace_id` / `session_id` / `call_id` / `turn_id`
- Contextvar `current_trace()` so LLM/tools attach without changing call signatures
- In-memory `TRACE_STORE` ring buffer (no Redis/Kafka)
- JSON lines on logger `cyb.trace`
- Config: `TRACE_LOGGING_ENABLED`, `TRACE_REDACTION`, `TRACE_STORE_MAX_TURNS`, `TRACE_DEBUG_API`

## Instrumented components

| Component | Where |
|-----------|--------|
| turn start/end | `agent._emit` / `begin_turn` |
| control_router | `agent.turn` |
| semantic_understanding + critic | `language_agent.py` |
| semantic_merge / extract | `agent.turn` |
| finance + state_update | `agent.turn` |
| planner | `agent.turn` |
| nlg | `language_agent.speak` |
| llm calls | `llm/client.py` |
| tools | `tools/executor.py` |
| stt / tts / e2e voice | `pipeline/media_loop.py` |

## Debug APIs

```text
GET /api/dev/trace/{trace_id}
GET /api/dev/trace/{trace_id}/timeline
GET /api/dev/trace/session/{session_id}
GET /api/dev/metrics/latency
```

Auth: same Bearer as chat. Production requires `TRACE_DEBUG_API=true` or `DEBUG=true`.

Chat responses include `trace_id` + `latency` map when tracing is on.

## Diagnose wrong answer

1. Take `trace_id` from chat JSON or logs
2. `GET /api/dev/trace/{trace_id}`
3. Inspect `stages` for `semantic_understanding` legs vs `finance` `computed_total`
4. If understanding shows `10000×3` but finance shows `25000` with two legs → critic/finance repaired
5. If finance shows `30000` → failure introduced before/at finance; check `fact_changes`

## Diagnose latency

1. `latency` on chat response or `/api/dev/trace/{id}/timeline`
2. Aggregates: `GET /api/dev/metrics/latency` → p50/p90/p99 per stage + `e2e_voice_user_stop_to_first_audio`

## Redaction

Masks OTP/PIN/CVV/passwords/cards (via `mask_secrets`), phones, UTR, Aadhaar.
Keeps amount×count structure for financial X-ray (needed to spot 25k vs 30k bugs).
