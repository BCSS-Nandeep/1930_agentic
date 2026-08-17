"""Background jobs. Translation/OCR/summary run here so the voice loop stays free."""

from __future__ import annotations

import json
from pathlib import Path

# IndicTrans2: NOT IMPLEMENTED until model weights are installed.
# PaddleOCR: NOT IMPLEMENTED until paddle/paddleocr are installed.
# Recording transcoding: requires ffmpeg (not installed on the scaffold host).


def translate_passthrough(original: str, language: str) -> dict:
    return {
        "original_text": original,
        "translated_text": original if language.startswith("en") else "",
        "original_language": language,
        "target_language": "en",
        "provider": "passthrough",
        "note": "IndicTrans2 NOT IMPLEMENTED on this host",
    }


def ocr_placeholder(path: str) -> dict:
    return {
        "source": "OCR",
        "status": "NOT IMPLEMENTED",
        "path": path,
        "fields": {},
    }


if __name__ == "__main__":
    print(json.dumps({"worker": "idle", "indictrans2": "NOT IMPLEMENTED", "paddleocr": "NOT IMPLEMENTED"}))
