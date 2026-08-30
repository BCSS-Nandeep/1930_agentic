"""Realtime Twilio media loop: VAD → STT → agent → TTS with barge-in.

Used when Pipecat is unavailable; also used as the reference implementation.
"""

from __future__ import annotations

import asyncio
import audioop
import json
import time
from fastapi import WebSocket, WebSocketDisconnect

from app.agent.agent import agent
from app.audio.codec import decode_mulaw_b64, encode_mulaw_b64
from app.audio.resampler import resample
from app.config import get_settings
from app.conversation.manager import ConversationManager
from app.conversation.session import ConversationState
from app.llm.prompts import GREETING_HI
from app.monitoring.logging import log_event
from app.monitoring.metrics import metrics
from app.monitoring.trace import TRACE_STORE, StageEvent, mark_first_audio
from app.stt import get_stt
from app.telephony.serializer import clear_audio, outbound_media
from app.tts import synthesize
from app.vad.silero import SileroVAD

_greeting_pcm: bytes | None = None
manager = ConversationManager()


async def warmup_greeting() -> bytes:
    global _greeting_pcm
    if _greeting_pcm:
        return _greeting_pcm
    try:
        _greeting_pcm = await synthesize(GREETING_HI)
    except Exception as exc:
        log_event("TTS", "greeting_failed", error=str(exc)[:200])
        _greeting_pcm = b""
    return _greeting_pcm


async def send_pcm(ws: WebSocket, stream_sid: str, pcm16k: bytes, cancel: asyncio.Event) -> None:
    s = get_settings()
    pcm8 = resample(pcm16k, s.internal_sample_rate, s.telephony_sample_rate)
    frame = 160 * 2  # 20ms @ 8kHz s16
    for i in range(0, len(pcm8), frame):
        if cancel.is_set():
            log_event("TTS", "cancelled")
            await ws.send_text(clear_audio(stream_sid))
            return
        chunk = pcm8[i : i + frame]
        if len(chunk) < frame:
            chunk = chunk + b"\x00" * (frame - len(chunk))
        payload = encode_mulaw_b64(chunk)
        await ws.send_text(outbound_media(stream_sid, payload))
        await asyncio.sleep(0.018)


async def run_media_session(ws: WebSocket, state: ConversationState) -> None:
    s = get_settings()
    vad = SileroVAD()
    stt = get_stt()
    metrics.calls_total += 1
    stream_sid = state.stream_sid
    speech_buf = bytearray()
    speaking = False
    last_voice = time.monotonic()
    cancel = asyncio.Event()
    tts_task: asyncio.Task | None = None
    call_t0 = time.perf_counter()

    async def play(text: str) -> None:
        nonlocal tts_task, cancel, stream_sid
        if tts_task and not tts_task.done():
            cancel.set()
            tts_task.cancel()
        cancel = asyncio.Event()
        t_tts = time.perf_counter()
        pcm = await synthesize(text)
        tts_ms = (time.perf_counter() - t_tts) * 1000
        metrics.observe_tts(tts_ms)
        mark_first_audio()
        tr = current_trace()
        if tr:
            tr.emit(
                StageEvent(
                    component="tts",
                    event="completed",
                    latency_ms=round(tts_ms, 1),
                    output_summary={"bytes": len(pcm)},
                )
            )
        log_event("AUDIO", "sent_to_twilio", bytes=len(pcm), call_id=str(state.call_id))
        tts_task = asyncio.create_task(send_pcm(ws, stream_sid, pcm, cancel))
        try:
            await tts_task
        except asyncio.CancelledError:
            pass

    log_event("CALL", "connected", call_id=str(state.call_id))
    greeted = False

    try:
        while True:
            raw = await ws.receive_text()
            data = json.loads(raw)
            event = data.get("event")
            if event == "connected":
                continue
            if event == "start":
                start = data.get("start") or {}
                stream_sid = start.get("streamSid") or data.get("streamSid") or stream_sid
                state.stream_sid = stream_sid
                custom = start.get("customParameters") or {}
                real_id = custom.get("call_id") or custom.get("callId")
                if real_id:
                    from app.conversation.session import SESSIONS

                    state = SESSIONS.adopt(state, real_id)
                    state.stream_sid = stream_sid
                log_event("AUDIO", "stream_connected", stream_sid=stream_sid, codec="mulaw", rate=8000, call_id=str(state.call_id))
                if not greeted:
                    greeted = True
                    greeting = await warmup_greeting()
                    first = await agent.turn(state, "")
                    if greeting:
                        cancel = asyncio.Event()
                        tts_task = asyncio.create_task(send_pcm(ws, stream_sid, greeting, cancel))
                    else:
                        await play(first.reply)
                continue
            if event == "stop" or event == "closed":
                log_event("CALL", "ended", call_id=str(state.call_id), reason="twilio_stop")
                break
            if event != "media":
                continue
            payload = (data.get("media") or {}).get("payload")
            if not payload:
                continue
            pcm8 = decode_mulaw_b64(payload)
            pcm16 = resample(pcm8, 8000, 16000)
            voiced = vad.speech_in_chunk(pcm16)
            now = time.monotonic()
            if voiced:
                if tts_task and not tts_task.done():
                    log_event("VAD", "caller_interrupted", call_id=str(state.call_id))
                    cancel.set()
                    tts_task.cancel()
                    state.interruption_generation += 1
                    state.agent_speaking = False
                    await ws.send_text(clear_audio(stream_sid))
                if not speaking:
                    log_event("VAD", "speech_started", call_id=str(state.call_id))
                    speaking = True
                    speech_buf = bytearray()
                speech_buf.extend(pcm16)
                last_voice = now
            elif speaking and (now - last_voice) * 1000 >= s.vad_min_silence_ms:
                speaking = False
                speech_ended_mono = time.perf_counter()
                log_event("VAD", "speech_ended", call_id=str(state.call_id), bytes=len(speech_buf))
                audio = bytes(speech_buf)
                speech_buf = bytearray()
                if audioop.rms(audio, 2) < 200:
                    continue
                t_stt = time.perf_counter()
                transcript = await stt.transcribe(audio, language=state.language)
                stt_ms = (time.perf_counter() - t_stt) * 1000
                metrics.observe_stt(stt_ms)
                if not transcript.strip():
                    continue
                t_turn = time.perf_counter()
                result = await agent.turn(state, transcript)
                if result.debug is not None:
                    result.debug.setdefault("stt_ms", round(stt_ms, 1))
                tid = (result.debug or {}).get("trace_id")
                stored = TRACE_STORE.get(tid) if tid else None
                if stored:
                    stored.speech_ended_mono = speech_ended_mono
                    stored.emit(
                        StageEvent(
                            component="stt",
                            event="completed",
                            latency_ms=round(stt_ms, 1),
                            output_summary={"chars": len(transcript)},
                        )
                    )
                metrics.observe_turn((time.perf_counter() - t_turn) * 1000 + stt_ms)
                await play(result.reply_tts or result.reply)
                # After TTS starts, annotate e2e voice on stored trace
                if stored and stored.speech_ended_mono is not None:
                    stored.first_audio_mono = time.perf_counter()
                    stored.e2e_voice_ms = (stored.first_audio_mono - stored.speech_ended_mono) * 1000
                    metrics.observe_e2e_voice(stored.e2e_voice_ms)
                if result.done:
                    metrics.calls_completed += 1
                    await asyncio.sleep(0.4)
                    break
    except WebSocketDisconnect:
        log_event("CALL", "ended", call_id=str(state.call_id), reason="disconnect")
        metrics.calls_failed += 1
    finally:
        metrics.call_duration_s.append(time.perf_counter() - call_t0)
        manager.end(str(state.call_id), reason=state.disconnect_reason or "complete")
