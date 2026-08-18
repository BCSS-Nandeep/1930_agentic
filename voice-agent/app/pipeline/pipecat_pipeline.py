"""Pipecat Twilio pipeline. Falls back if pipecat-ai is not installed."""

from __future__ import annotations


from fastapi import WebSocket

from app.config import get_settings
from app.conversation.session import ConversationState
from app.monitoring.logging import log_event
from app.pipeline.media_loop import run_media_session
from app.vad.silero import pipecat_vad_params


async def run_pipecat_session(websocket: WebSocket, state: ConversationState) -> None:
    try:
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.pipeline.pipeline import Pipeline
        from pipecat.pipeline.runner import PipelineRunner
        from pipecat.pipeline.task import PipelineParams, PipelineTask
        from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
        from pipecat.frames.frames import (
            EndFrame,
            Frame,
            OutputAudioRawFrame,
            StartFrame,
            TextFrame,
            TranscriptionFrame,
            UserStartedSpeakingFrame,
        )
        from pipecat.serializers.twilio import TwilioFrameSerializer
        from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport
    except Exception as exc:
        log_event("PIPECAT", "unavailable", error=str(exc)[:200])
        await run_media_session(websocket, state)
        return

    s = get_settings()
    serializer = TwilioFrameSerializer(
        stream_sid="",
        call_sid="",
        account_sid=s.twilio_account_sid,
        auth_token=s.twilio_auth_token,
    )
    vad_params = pipecat_vad_params()
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            vad_analyzer=SileroVADAnalyzer(params=vad_params) if vad_params else None,
            serializer=serializer,
        ),
    )

    from app.agent.agent import agent as grievance_agent
    from app.tts import synthesize

    class GrievanceProcessor(FrameProcessor):
        def __init__(self) -> None:
            super().__init__()
            self._greeted = False

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, StartFrame) and not self._greeted:
                self._greeted = True
                result = await grievance_agent.turn(state, "")
                await self.push_frame(TextFrame(result.reply), FrameDirection.DOWNSTREAM)
                return
            if isinstance(frame, UserStartedSpeakingFrame):
                log_event("VAD", "speech_started", call_id=str(state.call_id))
                await self.push_frame(frame, direction)
                return
            if isinstance(frame, TranscriptionFrame) and frame.text.strip():
                log_event("STT", "transcript_ready", text=frame.text[:120], call_id=str(state.call_id))
                result = await grievance_agent.turn(state, frame.text)
                await self.push_frame(TextFrame(result.reply), FrameDirection.DOWNSTREAM)
                if result.done:
                    await self.push_frame(EndFrame(), FrameDirection.DOWNSTREAM)
                return
            await self.push_frame(frame, direction)

    class SimpleTTS(FrameProcessor):
        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)
            if isinstance(frame, TextFrame):
                pcm = await synthesize(frame.text)
                await self.push_frame(
                    OutputAudioRawFrame(audio=pcm, sample_rate=16000, num_channels=1),
                    FrameDirection.DOWNSTREAM,
                )
                return
            await self.push_frame(frame, direction)

    pipeline = Pipeline(
        [
            transport.input(),
            GrievanceProcessor(),
            SimpleTTS(),
            transport.output(),
        ]
    )
    task = PipelineTask(pipeline, params=PipelineParams(allow_interruptions=True, enable_metrics=True))
    runner = PipelineRunner()
    log_event("PIPECAT", "started", call_id=str(state.call_id))
    await runner.run(task)
