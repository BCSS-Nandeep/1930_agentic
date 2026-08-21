# Models

Nothing is downloaded when the API starts. Missing models fail with a clear error.

| Role | Intended | Working without GPU |
|---|---|---|
| STT | faster-whisper `large-v3-turbo` on CUDA | `small` + `cpu` + `int8` |
| STT upgrade | AI4Bharat IndicConformer | Adapter only (`INDICCONFORMER_ENABLED=false`) |
| LLM | Qwen2.5-7B-Instruct via vLLM or `qwen2.5:7b` via Ollama | Heuristic extraction if `LLM_BASE_URL` empty |
| TTS | **IndicF5** (open-source Indian) | `edge-tts` `hi-IN-SwaraNeural`, then `espeak-ng -v hi` |
| VAD | Silero | Energy VAD fallback |

## IndicF5 (open-source Indian TTS)

Implemented in `voice-agent/app/tts/indicf5.py`.

```bash
pip install torch transformers soundfile huggingface_hub
python scripts/download_models.py --indicf5
```

```env
TTS_PROVIDER=indicf5
TTS_DEVICE=cuda
TTS_FALLBACK=espeak
INDICF5_REPO_ID=ai4bharat/IndicF5
INDICF5_MODEL_PATH=./data/models/indicf5/weights
INDICF5_REF_AUDIO=./data/models/indicf5/prompts/PAN_F_HAPPY_00001.wav
```

- GPU strongly recommended for conversational latency.
- If load fails, the factory falls back to `TTS_FALLBACK` (edge/espeak).
- Custom Indian speaker: set `INDICF5_REF_AUDIO` + matching `INDICF5_REF_TEXT`.

```env
WHISPER_MODEL=small
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
TTS_PROVIDER=edge
LLM_PROVIDER=ollama
LLM_BASE_URL=http://172.16.218.135:11434
LLM_MODEL=qwen2.5:7b
```

Ollama uses `/api/chat` on the base URL above.

For OpenAI-compatible vLLM instead:

```env
LLM_PROVIDER=vllm
LLM_BASE_URL=http://127.0.0.1:8001/v1
LLM_MODEL=Qwen/Qwen2.5-7B-Instruct
```

vLLM extras: `VLLM_GPU_MEMORY_UTILIZATION`, `VLLM_MAX_MODEL_LEN`.
