from app.audio.codec import decode_mulaw_b64, encode_mulaw_b64
from app.audio.resampler import resample


def test_mulaw_roundtrip_length():
    pcm8 = b"\x00\x10" * 160
    b64 = encode_mulaw_b64(pcm8)
    back = decode_mulaw_b64(b64)
    assert len(back) == len(pcm8)


def test_resample_8k_to_16k():
    pcm8 = b"\x00\x00" * 8000
    out = resample(pcm8, 8000, 16000)
    assert abs(len(out) - 16000 * 2) <= 8
