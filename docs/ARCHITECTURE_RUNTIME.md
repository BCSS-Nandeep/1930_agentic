# Runtime architecture (post Phases 0–15 incremental evolution)

**Authority:** Workflow (`plan_next` + `ConversationPhase`) owns actions.  
**LLM:** Optional extract/NLG only. Never mutates phase/tools/DB.  
**Orchestrator:** LangGraph (`LANGGRAPH_ENABLED`) sequences Hybrid B nodes; session state stays in `SESSIONS`.

## Runtime flow

```text
STT / chat text
  → LangGraph turn (receive → control → understand → check → speak|file)
      FastIntentRouter          (mechanical only when LANGUAGE_AGENT_MODE=agentic)
      LanguageAgent (Qwen3/Ollama): understand + optional critic
      finance.apply_financial_semantics  (Σ amount×count; debit_legs)
      sync_phase / plan_next    (policy / missing slots)
      LanguageAgent.speak ± NLG fallback
  → ResponseFormatter → TTS
  → on confirm: file_grievance (idempotent JSON + ticket_id)
```

Config: `LANGUAGE_AGENT_MODE=agentic` (alias `llm_first`), `OLLAMA_BASE_URL` / `OLLAMA_MODEL`
(or `LLM_BASE_URL` / `LLM_MODEL`). Heuristics are offline fallback only.

See also: `docs/AGENTIC_QWEN3_RUNTIME.md`

## Phase map

| Phase | Module |
|-------|--------|
| OPENER | greeting |
| DISCOVERY | narrative follow-ups |
| CLASSIFICATION | fraud_category |
| DETAIL_COLLECTION | SPECS slots |
| CLARIFICATION | correction |
| CONFIRMATION | spoken_summary + yes |
| COMPLETION | JSON save + close |

## Ownership note

`voice-agent/` is the live 1930 POC path.  
`backend/app/agents/` remains a **separate** dashboard/IVR stack — not called at runtime.

## Language brain complements (not a rule rewrite)

Hybrid B stays: workflow owns decisions/facts arithmetic.

Added agent roles that **think in language only**:

| Role | Module | Authority |
|------|--------|-----------|
| Semantic understanding | `understanding.semantic_understand` | Meaning → structured patch (validated) |
| Financial critic | `understanding.critic_financial_patch` | Corrects product-price vs debit confusions |
| Deterministic finance | `finance.apply_financial_semantics` | Totals = per × count |
| Planner | `question_planner.plan_next` | Next action / phase |

```text
Utterance
  → heuristic (soft prior)
  → SEMANTIC BRAIN (LLM understand)  [when narrative / multi-amount]
  → merge (semantic wins on financial meaning)
  → CRITIC (verify amount vs story)
  → finance arithmetic
  → workflow plan_next  (still deterministic)
```

Config: `SEMANTIC_AGENT_ENABLED`, `EXTRACTION_CRITIC_ENABLED`, `NLG_USE_LLM`,
`SEMANTIC_TOOL_LOOP_ENABLED`, `SEMANTIC_TOOL_LOOP_MAX_STEPS` (defaults on / 3).

### Read-only semantic tool loop

When the utterance is multi-amount, referential (`wahi`/`same`), or long narrative,
`semantic_tools.semantic_tool_loop` may call only:

- `list_amounts`
- `classify_amount_roles`
- `resolve_amount_reference`
- `get_known_financial`

Hard ban: workflow `next_phase`, writes, escalate. Seed observations run
deterministically first so product-vs-loss works even if the LLM only FINISHes.

## Security defaults

- `DEBUG=false`, `DEBUG_TRANSCRIPTS=false`
- Debug routes blocked in `APP_ENV=production`
- Optional `CHAT_API_TOKEN` for `/api/dev/chat`
- `CORS_ORIGINS` configurable

## Streaming status

- Telephony: TTS audio framed in 20ms μ-law chunks after full synth (not LLM token stream)
- Web: browser speech; interrupt flag bumps `interruption_generation`
- LLM: still non-streaming (`stream: False`) by design until measured need

## Tools (read-only first)

- `get_case_details`
- `get_fraud_incident_details`
- `get_transaction_details`
- `request_human_intervention` (flags session only; no dialer)
