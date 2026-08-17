# Licenses (inventory)

Record versions at scaffold time. Confirm upstream LICENSE files before any commercial deployment. GitHub presence ≠ commercial rights.

| Component | Repository / source | Version (pinned or image tag) | License (typical; verify) | Usage | Commercial notes |
| --- | --- | --- | --- | --- | --- |
| FastAPI | tiangolo/fastapi | 0.115.12 | MIT | API | OK |
| Uvicorn | encode/uvicorn | 0.34.2 | BSD-3 | ASGI | OK |
| SQLAlchemy | sqlalchemy | 2.0.40 | MIT | ORM | OK |
| Pydantic | pydantic | 2.11.3 | MIT | validation | OK |
| PyJWT | jpadilla/pyjwt | 2.10.1 | MIT | JWT | OK |
| bcrypt | python-bcrypt | 4.3.0 | Apache-2.0 | passwords | OK |
| httpx | encode/httpx | 0.28.1 | BSD-3 | HTTP | OK |
| LangGraph | langchain-ai/langgraph | 0.3.25 | MIT (verify extras) | workflow | Confirm current LICENSE |
| OpenAI SDK | openai/openai-python | 1.75.0 | Apache-2.0 | OpenAI-compat client | OK |
| Next.js | vercel/next.js | 15.3.x | MIT | dashboard | OK |
| React | facebook/react | 19.1 | MIT | UI | OK |
| PostgreSQL | postgres | 16.8 image | PostgreSQL | DB | OK |
| Redis | redis | 7.4 | RSALv2/SSPL/AGPLv3 variants | queue | **SSPL/RSAL — review** |
| MinIO | minio/minio | 2025-04-22 | AGPL-3.0 | object store | **AGPL — strong copyleft** |
| Keycloak | keycloak | 26.2.0 | Apache-2.0 | IdP | OK |
| vLLM | vllm-project/vllm | image latest | Apache-2.0 | LLM serve | OK |
| Qwen | QwenLM | weights via HF | **Qwen license / Tongyi** | LLM | **Not Apache; review for gov use** |
| IndicConformer | AI4Bharat | n/a here | research licenses vary | ASR | Verify before production |
| IndicF5 / Parler | Indic TTS repos | n/a | vary | TTS | Verify |
| IndicTrans2 | AI4Bharat | n/a | MIT-like / research | MT | Verify |
| IndicLID | AI4Bharat | n/a | vary | LID | Verify |
| Silero VAD | snakers4/silero-vad | n/a | MIT | VAD | Typically OK |
| faster-whisper | SYSTRAN | optional | MIT | ASR fallback | OK |
| PaddleOCR | PaddlePaddle | n/a | Apache-2.0 | OCR | OK |
| LiveKit | livekit | n/a | Apache-2.0 | SIP/WebRTC | Cloud ToS separate |
| Pipecat | pipecat-ai | n/a | BSD-2 | voice pipe | Verify |
| Windows SAPI | Microsoft | OS | proprietary | TTS POC | OS license |

This POC code: provided for the 1930-folder demonstration; add an explicit project LICENSE before publishing.
