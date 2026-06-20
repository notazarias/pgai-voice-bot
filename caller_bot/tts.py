"""
Streaming text-to-speech via ElevenLabs.

We request mu-law 8kHz output directly (ElevenLabs supports this output
format), which means the bytes we get back can be sent straight to Twilio
without any resampling - this keeps latency low, which matters a lot for
not sounding robotic/laggy on the call.
"""

import logging
from typing import AsyncGenerator

import httpx

logger = logging.getLogger("caller_bot.tts")

ELEVENLABS_STREAM_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream"


class StreamingTTS:
    def __init__(self, api_key: str, voice_id: str, model_id: str = "eleven_turbo_v2_5"):
        self._api_key = api_key
        self._voice_id = voice_id
        self._model_id = model_id

    async def synthesize(self, text: str) -> AsyncGenerator[bytes, None]:
        """Yields raw mulaw 8kHz audio chunks for the given text."""
        url = ELEVENLABS_STREAM_URL.format(voice_id=self._voice_id)
        headers = {
            "xi-api-key": self._api_key,
            "Content-Type": "application/json",
        }
        # ulaw_8000 output format means Twilio can play it back with zero
        # conversion on our end.
        params = {"output_format": "ulaw_8000"}
        payload = {
            "text": text,
            "model_id": self._model_id,
            "voice_settings": {
                "stability": 0.45,
                "similarity_boost": 0.75,
                "style": 0.3,
                "use_speaker_boost": True,
            },
            # slight speed variance keeps it from sounding metronomic across
            # many calls/turns
            "optimize_streaming_latency": 3,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            async with client.stream(
                "POST", url, headers=headers, params=params, json=payload
            ) as response:
                if response.status_code != 200:
                    body = await response.aread()
                    logger.error(
                        "ElevenLabs TTS error %s: %s", response.status_code, body
                    )
                    response.raise_for_status()
                async for chunk in response.aiter_bytes(chunk_size=1024):
                    if chunk:
                        yield chunk
