# Phase 1 — Production configuration checklist (Gama)

**Date:** 2026-08-25  
**Repo branch:** `poc` (local has uncommitted architecture changes; remote tip `5240399`)  
**Rule:** No secret values in this document.

## Config inventory

| Variable | Code default | Prod required? | Safe default? | Notes |
|----------|--------------|----------------|---------------|-------|
| `APP_ENV` | `development` | **Yes** → `production` | No | Controls debug gate, extract redaction |
| `DEBUG` | `false` | Must stay `false` | Yes | Debug session dump |
| `DEBUG_TRANSCRIPTS` | `false` | Must stay `false` | Yes | Raw STT in logs |
| `LOG_LEVEL` | `INFO` | `INFO` or `WARNING` | Yes | |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Yes | Yes | uvicorn bind |
| `CHAT_API_TOKEN` | empty | **Yes for public HTTPS** | **Unsafe empty** | Empty = open `/api/dev/chat` |
| `CORS_ORIGINS` | `*` | Explicit origins | **Unsafe `*`** | Browser POC only |
| `STT_PROVIDER` | `faster_whisper` | Yes (telephony) | Yes | Web mic uses browser STT |
| `WHISPER_*` | small/cpu/int8 | Tune for GPU1 | Yes | Gama previously used cuda |
| `LLM_PROVIDER` | `vllm` | `ollama` on Gama | — | |
| `LLM_BASE_URL` | empty | Local Ollama `:11435` | — | Must not point at dead ICCC IP |
| `LLM_MODEL` | Qwen instruct | `qwen2.5:7b` | — | |
| `NLG_USE_LLM` | `false` | Keep `false` unless measured | Yes | Latency |
| `TTS_PROVIDER` | `edge` | `espeak` on Gama (Edge 403) | — | |
| `TTS_FALLBACK` | `espeak` | Yes | Yes | |
| `TWILIO_*` | empty | Only if telephony live | — | Not required for web POC |
| `VERIFY_TWILIO_SIGNATURE` | `true` | true if Twilio | Yes | |
| `PUBLIC_BASE_URL` / `PUBLIC_WSS_URL` | empty | Needed for Twilio WSS | — | |
| Database | none in voice-agent | N/A | — | JSON files only |
| Redis / pgvector | none | **Not needed** | — | |

## Unsafe / development-only

1. **`CHAT_API_TOKEN` empty** — `/api/dev/chat` accepts anyone (Gama public `:3004`).
2. **`CORS_ORIGINS=*`** — any browser origin.
3. **`APP_ENV=development`** (if left default) — weaker gates.
4. **`.env.example` seed passwords / `SERVICE_TOKEN`** — backend stack leftovers; voice-agent ignores most via `extra=ignore`, but example is misleading.
5. **Example `LLM_BASE_URL=http://172.16.218.135:11434`** — stale ICCC; Gama must use `127.0.0.1:11435`.

## Production-ready today (code)

- Debug transcripts off by default
- Debug route blocked when `APP_ENV=production`
- Twilio signature verify default on
- `nlg_use_llm=false` default
- LLM extract schema validation
- Tool allowlist + phase checks

## Gama deploy facts (from prior ops + this audit)

| Item | Value |
|------|--------|
| Path | `/home/ashishratna/apps/1930_agentic` |
| Process | `start_gama.sh` → uvicorn `:8000` |
| Public | HTTPS proxy `:3004` → `:8000` |
| LLM | Dedicated Ollama GPU1 `:11435` |
| Deploy method historically | **rsync** of working tree (not always git pull) |
| User instruction now | **git commit + push `poc` → `ssh gama` → pull → redeploy** |

## Checklist before next Gama deploy

- [ ] Set `APP_ENV=production` on Gama `.env`
- [ ] Set non-empty `CHAT_API_TOKEN` (or accept Phase 2 code: require token when production)
- [ ] Set `CORS_ORIGINS` to exact public origin(s), e.g. `https://103.211.36.242:3004`
- [ ] Confirm `LLM_BASE_URL=http://127.0.0.1:11435` and `TTS_PROVIDER=espeak`
- [ ] Confirm `DEBUG=false` / `DEBUG_TRANSCRIPTS=false`
- [ ] Commit + push architecture changes to `poc`
- [ ] On Gama: pull that commit (or approved sync), restart uvicorn + 3004 HTTPS proxy + Ollama if needed
- [ ] Smoke: `/health`, HTTPS chat, mic (no secrets in logs)

## Explicit non-goals this phase

- No Redis/Kafka/pgvector
- No LLM streaming
- No config value changes applied yet (audit only)
- No Gama restart
