"""
Audio format helpers.

Twilio Media Streams sends/receives audio as base64-encoded mu-law (G.711 ulaw)
at 8kHz, mono. Deepgram's streaming API can accept mulaw directly (we tell it
the encoding), so no conversion is needed on the STT input side. ElevenLabs
TTS, by default, gives us back PCM or mp3 - we request mulaw 8khz output
directly from ElevenLabs to avoid doing our own resampling/conversion, which
keeps this file mostly just base64 framing helpers.
"""

import base64
import audioop


def b64_to_bytes(b64_str: str) -> bytes:
    return base64.b64decode(b64_str)


def bytes_to_b64(data: bytes) -> str:
    return base64.b64encode(data).decode("utf-8")


def mulaw_to_pcm16(mulaw_bytes: bytes) -> bytes:
    """Convert 8-bit mu-law to 16-bit linear PCM. Useful if you need to feed
    audio to a library that expects PCM rather than mulaw directly."""
    return audioop.ulaw2lin(mulaw_bytes, 2)


def pcm16_to_mulaw(pcm_bytes: bytes) -> bytes:
    """Convert 16-bit linear PCM to 8-bit mu-law, for sending back to Twilio."""
    return audioop.lin2ulaw(pcm_bytes, 2)


def chunk_bytes(data: bytes, chunk_size: int):
    """Yield successive chunk_size-sized byte chunks from data."""
    for i in range(0, len(data), chunk_size):
        yield data[i : i + chunk_size]
