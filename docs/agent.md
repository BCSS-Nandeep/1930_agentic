# Grievance agent

Hybrid interviewer:

```text
transcript → safety → extract (heuristic + optional LLM JSON)
        → Pydantic merge / corrections
        → deterministic missing-field engine
        → optional LLM rephrase of ONE question
        → speak
        → confirm → JSON file
```

The LLM never: freezes accounts, files FIR, runs SQL/shell/HTTP, or marks completion by itself.

Completion = required fields present AND caller confirmation.

Output: `data/grievances/{call_id}.json` with `null` for unknown values.

Role prompt: `voice-agent/app/llm/prompts.py`.

Text test:

```bash
cd voice-agent
python -m app.dev_chat
```
