"""IndicF5 TTS provider tests (mocked — no torch required)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from app.config import get_settings
from app.tts.indicf5 import IndicF5Provider, _to_pcm16


def test_to_pcm16_float_resample():
    # 0.5 second of 24 kHz float audio → 16 kHz int16
    samples = np.sin(np.linspace(0, 20, 12000)).astype(np.float32) * 0.5
    pcm = _to_pcm16(samples, src_rate=24000, dst_rate=16000)
    assert isinstance(pcm, (bytes, bytearray))
    assert len(pcm) > 1000
    assert len(pcm) % 2 == 0


def test_to_pcm16_int16_passthrough_same_rate():
    arr = (np.random.randn(1600) * 1000).astype(np.int16)
    pcm = _to_pcm16(arr, src_rate=16000, dst_rate=16000)
    assert pcm == arr.tobytes()


@pytest.mark.asyncio
async def test_indicf5_synthesize_mocked(tmp_path: Path):
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"RIFF" + b"\x00" * 100)

    fake_audio = np.zeros(4800, dtype=np.float32)

    provider = IndicF5Provider()
    provider._ready = True
    provider._ema_model = MagicMock()
    provider._vocoder = MagicMock()
    provider._ref_audio = str(ref)
    provider._ref_text = "test prompt"
    provider._sample_rate = 24000
    provider._device = "cpu"
    provider._nfe_step = 16
    provider._cfg_strength = 2.0
    provider._speed = 1.0

    with patch(
        "f5_tts.infer.utils_infer.preprocess_ref_audio_text",
        return_value=("ref.wav", "test"),
    ), patch(
        "f5_tts.infer.utils_infer.infer_process",
        return_value=(fake_audio, 24000, None),
    ) as infer:
        pcm = await provider.synthesize("Namaste. Main madad karunga.")
    assert len(pcm) > 0
    infer.assert_called_once()
    assert "Namaste" in infer.call_args.args[2] or "madad" in infer.call_args.args[2].lower()


def test_indicf5_load_requires_torch():
    provider = IndicF5Provider()
    # Environment has no torch — load must fail clearly.
    with pytest.raises(RuntimeError, match="torch|transformers|IndicF5"):
        provider.load()
    assert provider._ready is False


def test_factory_falls_back_when_indicf5_unavailable(monkeypatch):
    from app.tts import get_tts, reset_tts
    from app.tts.espeak import EspeakTTSProvider
    from app.tts.edge import EdgeTTSProvider

    get_settings.cache_clear()
    reset_tts()
    monkeypatch.setenv("TTS_PROVIDER", "indicf5")
    monkeypatch.setenv("TTS_FALLBACK", "espeak")
    get_settings.cache_clear()

    with patch.object(IndicF5Provider, "load", side_effect=RuntimeError("no gpu")):
        tts = get_tts()
        assert isinstance(tts, (EspeakTTSProvider, EdgeTTSProvider))
        assert tts.name in {"espeak", "edge"}

    reset_tts()
    get_settings.cache_clear()
