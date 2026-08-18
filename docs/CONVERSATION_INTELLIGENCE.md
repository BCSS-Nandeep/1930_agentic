# Conversation intelligence

POC only. Not official 1930 / NCRP. Twilio is unchanged.

## Research findings

Task-oriented dialogue (slot filling + dialogue-state tracking) is the right family: [ConvLab-3](https://github.com/ConvLab/ConvLab-3) (Apache-2.0), Rasa stories/slots, and TOD papers on mixed-initiative + belief state. Human-like intake is **acknowledge + extract-all + next-best-question**, not a fixed form. Semantic duplicate questions are the same **slot id**, not string equality.

Pipecat stays out of this layer. Later: Pipecat → STT → this manager → TTS.

## Candidates

| | PydanticAI | LangGraph | Custom Pydantic + policy |
|---|---|---|---|
| Repo | [pydantic/pydantic-ai](https://github.com/pydantic/pydantic-ai) MIT | [langchain-ai/langgraph](https://github.com/langchain-ai/langgraph) MIT | this repo |
| Structured output | Yes | Yes (via LC) | Yes (`complete_json` + Pydantic) |
| State ownership | Agent graph | Graph checkpoint | Application |
| Local Ollama | OpenAI-compat | Yes | Already wired |
| Complexity | New stack | New stack | Lowest |
| Loop control | Prompt-dependent | Graph-dependent | Deterministic planner |

PydanticAI is a good extractor for greenfield apps. It does **not** fix this bug by itself: the loop was in **policy + heuristics**, not missing a framework. LangGraph is already unused in `backend`. **Selected: single agent + deterministic DST/planner + optional LLM NLG.**

## Root cause of looping

1. `financial_loss.occurred` was set only when an **amount** parsed. “पैसे चले गए” / “भाई के अकाउंट से” did not count as loss.
2. `select_next_question` re-asked **required** slots forever (`asked` only skipped optionals).
3. Generic `website`/`link` classified **PHISHING**, then the loss slot stayed empty, so the LLM rephrased the same loss question.
4. Short answers (`haan`) were not bound to `last_question_field`.
5. NLG rephrased the slot question with **no acknowledgement** and no multi-fact update.

## Architecture implemented

```
transcript → STT repair → extract-all (heuristic + optional LLM)
         → validate/patch grievance + FactMemory
         → narrative cues + phase
         → question planner (follow-up vs slot; never repeat slot)
         → NLG (short ack + one question; optional LLM rewrite)
```

LLM never replaces committed state.

## Limitations

Heuristics miss uncommon phrasings; Ollama rewrite can still drift (discarded if empty). Bank is optional so the golden UPI path can ask UTR before bank. Full officer confirmation still needs remaining required fields (date after UTR).
