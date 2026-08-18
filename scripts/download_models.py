#!/usr/bin/env python3
"""Do not auto-download huge models at app startup. Run this explicitly."""

from __future__ import annotations

import argparse

HELP = """
Model download is explicit (never on uvicorn startup).

faster-whisper (CPU POC):
  python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

faster-whisper (GPU):
  python -c "from faster_whisper import WhisperModel; WhisperModel('large-v3-turbo', device='cuda', compute_type='float16')"

Qwen via vLLM (separate process, GPU):
  python -m vllm.entrypoints.openai.api_server --model Qwen/Qwen2.5-7B-Instruct --max-model-len $VLLM_MAX_MODEL_LEN

IndicF5 / IndicConformer:
  Not bundled. Place checkpoints and set INDICF5_MODEL_PATH / INDICCONFORMER_MODEL_PATH.
  See docs/models.md
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Print model setup commands")
    parser.add_argument("--whisper", default="", help="Optionally preload a whisper model name")
    args = parser.parse_args()
    print(HELP)
    if args.whisper:
        from faster_whisper import WhisperModel

        WhisperModel(args.whisper, device="cpu", compute_type="int8")
        print("Loaded", args.whisper)


if __name__ == "__main__":
    main()
