"""
Streaming speech-to-text via Deepgram.

This wraps Deepgram's live transcription websocket. We feed it raw mulaw
audio chunks as they arrive from Twilio, and it gives us back interim and
final transcripts. We use Deepgram's endpointing (utterance-end detection)
to figure out when the PGAI agent has actually finished a turn, rather than
guessing based on a fixed silence timer - this is what makes turn-taking feel
natural instead of laggy or trigger-happy.
"""

import asyncio
import logging
from typing import Awaitable, Callable, Optional

from deepgram import (
    DeepgramClient,
    DeepgramClientOptions,
    LiveTranscriptionEvents,
    LiveOptions,
)

logger = logging.getLogger("caller_bot.stt")


class StreamingSTT:
    """One instance per active call."""

    def __init__(
        self,
        api_key: str,
        on_final_transcript: Callable[[str], Awaitable[None]],
        on_speech_started: Optional[Callable[[], Awaitable[None]]] = None,
    ):
        """
        on_final_transcript: called with the full utterance text once
            Deepgram signals the agent has finished speaking (UtteranceEnd).
        on_speech_started: called as soon as Deepgram detects the agent has
            started talking again - used to implement barge-in (interrupt
            our own TTS playback if the agent starts speaking while we're
            still talking, and vice versa for completeness).
        """
        self._on_final_transcript = on_final_transcript
        self._on_speech_started = on_speech_started
        self._client = DeepgramClient(
            api_key, config=DeepgramClientOptions(options={"keepalive": "true"})
        )
        self._connection = None
        self._accumulated_text = ""

    async def start(self):
        self._connection = self._client.listen.asynclive.v("1")

        async def on_message(self_inner, result, **kwargs):
            sentence = result.channel.alternatives[0].transcript
            if not sentence:
                return
            if result.is_final:
                self._accumulated_text += (" " + sentence) if self._accumulated_text else sentence

        async def on_utterance_end(self_inner, utterance_end, **kwargs):
            text = self._accumulated_text.strip()
            self._accumulated_text = ""
            if text:
                await self._on_final_transcript(text)

        async def on_speech_started(self_inner, speech_started, **kwargs):
            if self._on_speech_started:
                await self._on_speech_started()

        async def on_error(self_inner, error, **kwargs):
            logger.error("Deepgram error: %s", error)

        self._connection.on(LiveTranscriptionEvents.Transcript, on_message)
        self._connection.on(LiveTranscriptionEvents.UtteranceEnd, on_utterance_end)
        self._connection.on(LiveTranscriptionEvents.SpeechStarted, on_speech_started)
        self._connection.on(LiveTranscriptionEvents.Error, on_error)

        options = LiveOptions(
            model="nova-2-phonecall",
            language="en-US",
            encoding="mulaw",
            sample_rate=8000,
            channels=1,
            interim_results=True,
            utterance_end_ms="1000",
            vad_events=True,
            endpointing=300,
            smart_format=True,
        )

        started = await self._connection.start(options)
        if not started:
            raise RuntimeError("Failed to start Deepgram connection")
        logger.info("Deepgram streaming connection started")

    async def send_audio(self, mulaw_chunk: bytes):
        if self._connection:
            await self._connection.send(mulaw_chunk)

    async def finish(self):
        if self._connection:
            await self._connection.finish()
