"""WAV → STT → agent → TTS WAV. No Twilio.

Usage (from voice-agent/):
    python -m app.test_audio path/to/utterance.wav
"""

from __future__ import annotations

import argparse
import asyncio
import json
import wave
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1].parent / ".env")

from app.agent.agent import agent
from app.audio.resampler import resample
from app.conversation.session import SESSIONS
from app.stt import get_stt
from app.tts import synthesize


async def _run(wav_path: Path, out_path: Path) -> None:
    with wave.open(str(wav_path), "rb") as wf:
        pcm = wf.readframes(wf.getnframes())
        rate = wf.getframerate()
        sw = wf.getsampwidth()
        ch = wf.getnchannels()
    if sw != 2:
        raise SystemExit("Need 16-bit PCM WAV")
    if ch != 1:
        raise SystemExit("Need mono WAV")
    if rate != 16000:
        pcm = resample(pcm, rate, 16000)
    stt = get_stt()
    text = await stt.transcribe(pcm, language="hi")
    print("STT:", text)
    state = SESSIONS.create(caller_phone="wav-test")
    greet = await agent.turn(state, "")
    print("Agent greeting:", greet.reply)
    result = await agent.turn(state, text)
    print("Agent:", result.reply)
    print(json.dumps(state.grievance.dump_public(), ensure_ascii=False, indent=2)[:1500])
    audio = await synthesize(result.reply)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(audio)
    print("Wrote", out_path)
    SESSIONS.drop(str(state.call_id))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("wav")
    p.add_argument("-o", "--out", default="data/calls/test_tts.wav")
    args = p.parse_args()
    asyncio.run(_run(Path(args.wav), Path(args.out)))


if __name__ == "__main__":
    main()
