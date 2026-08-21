#!/usr/bin/env python3
"""Do not auto-download huge models at app startup. Run this explicitly."""

from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDICF5_DIR = ROOT / "data" / "models" / "indicf5"

HELP = """
Model download is explicit (never on uvicorn startup).

faster-whisper (CPU POC):
  python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

faster-whisper (GPU):
  python -c "from faster_whisper import WhisperModel; WhisperModel('large-v3-turbo', device='cuda', compute_type='float16')"

Qwen via vLLM (separate process, GPU):
  python -m vllm.entrypoints.openai.api_server --model Qwen/Qwen2.5-7B-Instruct --max-model-len $VLLM_MAX_MODEL_LEN

IndicF5 / IndicConformer:
  # Optional deps (GPU recommended for real-time):
  pip install torch transformers soundfile huggingface_hub

  # Download model + default voice prompt into data/models/indicf5
  python scripts/download_models.py --indicf5

  # Then in .env:
  #   TTS_PROVIDER=indicf5
  #   TTS_DEVICE=cuda   # or cpu (slow)
  #   TTS_FALLBACK=espeak
  #   INDICF5_REPO_ID=ai4bharat/IndicF5
  # Optional custom speaker clone:
  #   INDICF5_REF_AUDIO=/path/to/hindi_speaker.wav
  #   INDICF5_REF_TEXT="exact transcript of that wav"

  See docs/models.md
"""


def download_indicf5(repo_id: str = "ai4bharat/IndicF5") -> None:
    try:
        from huggingface_hub import hf_hub_download, snapshot_download
    except ImportError as exc:
        raise SystemExit(
            "huggingface_hub is required. Install with: pip install huggingface_hub"
        ) from exc

    INDICF5_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {repo_id} → {INDICF5_DIR}")
    snapshot_download(
        repo_id=repo_id,
        local_dir=str(INDICF5_DIR / "weights"),
        local_dir_use_symlinks=False,
    )
    prompt = hf_hub_download(
        repo_id=repo_id,
        filename="prompts/PAN_F_HAPPY_00001.wav",
        local_dir=str(INDICF5_DIR),
        local_dir_use_symlinks=False,
    )
    print("Prompt ready:", prompt)
    print()
    print("Set in .env:")
    print("  TTS_PROVIDER=indicf5")
    print(f"  INDICF5_MODEL_PATH={INDICF5_DIR / 'weights'}")
    print(f"  INDICF5_REF_AUDIO={prompt}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Print model setup commands / download IndicF5")
    parser.add_argument("--whisper", default="", help="Optionally preload a whisper model name")
    parser.add_argument("--indicf5", action="store_true", help="Download IndicF5 weights + prompt")
    parser.add_argument("--indicf5-repo", default="ai4bharat/IndicF5", help="HF repo id for IndicF5")
    args = parser.parse_args()
    if args.indicf5:
        download_indicf5(args.indicf5_repo)
        return
    print(HELP)
    if args.whisper:
        from faster_whisper import WhisperModel

        WhisperModel(args.whisper, device="cpu", compute_type="int8")
        print("Loaded", args.whisper)


if __name__ == "__main__":
    main()
