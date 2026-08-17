# AI models

| Component | Intended | This host |
| --- | --- | --- |
| LLM | Qwen via vLLM OpenAI API | `LLM_BASE_URL` empty → workflow reasoner (deterministic tools). Not a fake LLM JSON dump. |
| ASR | AI4Bharat IndicConformer | Adapter present; weights **NOT IMPLEMENTED**. Fallback: browser STT or faster-whisper if installed. |
| LID | IndicLID | Heuristic script + romanized Telugu/Hindi markers |
| TTS | IndicF5 / Indic Parler | **NOT IMPLEMENTED**. Working: Windows SAPI |
| Translation | IndicTrans2 | **NOT IMPLEMENTED**. Original transcript stored; translation blank unless English |
| OCR | PaddleOCR | **NOT IMPLEMENTED**. Uploads still hashed and stored |
| VAD | Silero | **NOT IMPLEMENTED**. Browser VAD |

Env:

```
LLM_PROVIDER=qwen
LLM_BASE_URL=
LLM_MODEL=
ASR_PROVIDER=faster_whisper
TTS_PROVIDER=sapi
```

Do not hard-code model names in business logic (see `app/config.py`).
