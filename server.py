"""
FastAPI server that:
  1. Answers Twilio's webhook for an outbound call and returns TwiML that
     opens a bidirectional Media Stream back to our /media-stream WebSocket.
  2. On that WebSocket, runs the live loop: incoming agent audio -> Deepgram
     STT -> on each finished agent utterance, ask Claude (via
     ConversationManager) what the patient says next -> ElevenLabs TTS ->
     stream audio back to Twilio.
  3. Saves a full transcript and both audio tracks to disk per call.

Run with: uvicorn server:app --host 0.0.0.0 --port 8000
(then expose via ngrok, see README)
"""

import asyncio
import base64
import json
import logging
import os
import time
import wave
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from caller_bot.audio_utils import b64_to_bytes, bytes_to_b64
from caller_bot.conversation import ConversationManager
from caller_bot.persona import get_scenario
from caller_bot.stt import StreamingSTT
from caller_bot.tts import StreamingTTS

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logger = logging.getLogger("server")

app = FastAPI()

ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
DEEPGRAM_API_KEY = os.environ["DEEPGRAM_API_KEY"]
ELEVENLABS_API_KEY = os.environ["ELEVENLABS_API_KEY"]
ELEVENLABS_VOICE_ID = os.environ.get("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")

RECORDINGS_DIR = Path(__file__).parent / "recordings"
TRANSCRIPTS_DIR = Path(__file__).parent / "transcripts"
RECORDINGS_DIR.mkdir(exist_ok=True)
TRANSCRIPTS_DIR.mkdir(exist_ok=True)

# In-memory map of call_sid -> scenario_id, populated right before we place
# each outbound call from call_runner.py, so the webhook knows which persona
# to load for this specific call.
PENDING_CALL_SCENARIOS: dict[str, str] = {}


@app.post("/register-scenario")
async def register_scenario(request: Request):
    """call_runner.py calls this right before/after placing the call so we
    know which persona to load when Twilio hits /twiml for that Call SID."""
    body = await request.json()
    call_sid = body["call_sid"]
    scenario_id = body["scenario_id"]
    PENDING_CALL_SCENARIOS[call_sid] = scenario_id
    return {"status": "ok"}


@app.post("/twiml")
async def twiml_handler(request: Request):
    """Twilio hits this when the call connects. We return TwiML that opens
    a bidirectional media stream to our websocket, passing the scenario id
    as a custom parameter so /media-stream knows which persona to load.

    Twilio webhook can arrive before our /register-scenario call lands
    (both happen right after client.calls.create() returns), so we retry
    briefly rather than silently falling back to the default scenario."""
    form = await request.form()
    call_sid = form.get("CallSid", "")

    scenario_id = None
    for _ in range(20):  # ~2s total, 100ms steps
        scenario_id = PENDING_CALL_SCENARIOS.get(call_sid)
        if scenario_id:
            break
        await asyncio.sleep(0.1)
    if not scenario_id:
        logger.warning(
            "No scenario registered for call_sid=%s after waiting; defaulting to simple_schedule",
            call_sid,
        )
        scenario_id = "simple_schedule"

    public_host = os.environ["PUBLIC_BASE_URL"].replace("https://", "").replace("http://", "")

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="wss://{public_host}/media-stream">
      <Parameter name="scenario_id" value="{scenario_id}" />
      <Parameter name="call_sid" value="{call_sid}" />
    </Stream>
  </Connect>
</Response>"""
    return Response(content=twiml, media_type="text/xml")


class CallSession:
    """Holds all the live state for one in-progress call."""

    def __init__(self, ws: WebSocket, scenario_id: str, call_sid: str):
        self.ws = ws
        self.call_sid = call_sid
        self.scenario = get_scenario(scenario_id)
        self.conversation = ConversationManager(
            scenario=self.scenario,
            anthropic_api_key=ANTHROPIC_API_KEY,
            model=ANTHROPIC_MODEL,
        )
        self.tts = StreamingTTS(api_key=ELEVENLABS_API_KEY, voice_id=ELEVENLABS_VOICE_ID)
        self.stream_sid: str | None = None
        self.bot_is_speaking = False
        self.agent_audio_frames: list[bytes] = []  # mulaw bytes, agent side
        self.bot_audio_frames: list[bytes] = []  # mulaw bytes, our patient bot side
        self._tts_task: asyncio.Task | None = None
        self._hung_up = False

    async def handle_final_transcript(self, text: str):
        logger.info("[%s] AGENT SAID: %s", self.call_sid, text)
        self.conversation.record_agent_turn(text)

        if self.conversation.is_done():
            await self._say("Okay, that's all I needed, thank you, bye now.")
            await asyncio.sleep(2)
            self._hung_up = True
            return

        reply = await self.conversation.respond_to_agent()
        logger.info("[%s] PATIENT BOT SAYS: %s", self.call_sid, reply)
        await self._say(reply)

    async def handle_agent_started_speaking(self):
        # Barge-in support: if our bot is mid-utterance and the agent starts
        # talking again (e.g. it's continuing past what we thought was the
        # end of its turn), stop our playback so we don't talk over it.
        if self.bot_is_speaking and self._tts_task and not self._tts_task.done():
            self._tts_task.cancel()
            self.bot_is_speaking = False
            logger.info("[%s] Bot playback interrupted (agent kept talking)", self.call_sid)

    async def _say(self, text: str):
        self.bot_is_speaking = True
        self._tts_task = asyncio.create_task(self._stream_tts(text))
        try:
            await self._tts_task
        except asyncio.CancelledError:
            pass
        finally:
            self.bot_is_speaking = False

    async def _stream_tts(self, text: str):
        async for chunk in self.tts.synthesize(text):
            self.bot_audio_frames.append(chunk)
            media_message = {
                "event": "media",
                "streamSid": self.stream_sid,
                "media": {"payload": bytes_to_b64(chunk)},
            }
            await self.ws.send_text(json.dumps(media_message))

    def save_artifacts(self):
        """Write transcript + both audio tracks to disk."""
        ts = int(time.time())
        base_name = f"{self.scenario.id}_{ts}"

        transcript_path = TRANSCRIPTS_DIR / f"{base_name}.txt"
        with open(transcript_path, "w") as f:
            f.write(f"Scenario: {self.scenario.name}\n")
            f.write(f"Call SID: {self.call_sid}\n")
            f.write("-" * 60 + "\n")
            f.write("\n".join(self.conversation.transcript_lines()))
        logger.info("Saved transcript to %s", transcript_path)

        _write_mulaw_as_wav(
            self.agent_audio_frames, RECORDINGS_DIR / f"{base_name}_agent.wav"
        )
        _write_mulaw_as_wav(
            self.bot_audio_frames, RECORDINGS_DIR / f"{base_name}_patientbot.wav"
        )
        _mix_to_single_wav(
            self.agent_audio_frames,
            self.bot_audio_frames,
            RECORDINGS_DIR / f"{base_name}_full_call.wav",
        )
        logger.info("Saved audio recordings for %s", base_name)


def _write_mulaw_as_wav(mulaw_frames: list[bytes], out_path: Path):
    """Write raw mulaw frames into a playable .wav (mulaw-encoded)."""
    import audioop

    data = b"".join(mulaw_frames)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        pcm = audioop.ulaw2lin(data, 2) if data else b""
        wf.writeframes(pcm)


def _mix_to_single_wav(agent_frames: list[bytes], bot_frames: list[bytes], out_path: Path):
    """Best-effort interleave/mix of both tracks into one listenable file.
    This is a simple sequential concatenation fallback when exact timing
    alignment isn't tracked; for true overlap mixing you'd timestamp each
    chunk and sum samples. Good enough for reviewing call content."""
    import audioop

    agent_pcm = audioop.ulaw2lin(b"".join(agent_frames), 2) if agent_frames else b""
    bot_pcm = audioop.ulaw2lin(b"".join(bot_frames), 2) if bot_frames else b""
    max_len = max(len(agent_pcm), len(bot_pcm))
    agent_pcm = agent_pcm.ljust(max_len, b"\x00")
    bot_pcm = bot_pcm.ljust(max_len, b"\x00")
    mixed = audioop.add(agent_pcm, bot_pcm, 2)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(mixed)


@app.websocket("/media-stream")
async def media_stream(ws: WebSocket):
    await ws.accept()
    session: CallSession | None = None
    stt: StreamingSTT | None = None

    try:
        async for raw_message in ws.iter_text():
            msg = json.loads(raw_message)
            event = msg.get("event")

            if event == "connected":
                continue

            elif event == "start":
                start = msg["start"]
                stream_sid = start["streamSid"]
                custom_params = start.get("customParameters", {})
                scenario_id = custom_params.get("scenario_id", "simple_schedule")
                call_sid = custom_params.get("call_sid", stream_sid)

                session = CallSession(ws, scenario_id, call_sid)
                session.stream_sid = stream_sid

                stt = StreamingSTT(
                    api_key=DEEPGRAM_API_KEY,
                    on_final_transcript=session.handle_final_transcript,
                    on_speech_started=session.handle_agent_started_speaking,
                )
                await stt.start()

                # Open with the patient's opening line once the stream is live.
                opening = session.conversation.opening_line()
                logger.info("[%s] PATIENT BOT OPENS: %s", session.call_sid, opening)
                await session._say(opening)

            elif event == "media":
                if session is None or stt is None:
                    continue
                payload = msg["media"]["payload"]
                mulaw_chunk = b64_to_bytes(payload)
                session.agent_audio_frames.append(mulaw_chunk)
                await stt.send_audio(mulaw_chunk)

            elif event == "stop":
                break

            if session and session._hung_up:
                break

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected")
    finally:
        if stt:
            await stt.finish()
        if session:
            session.save_artifacts()


@app.get("/health")
async def health():
    return {"status": "ok"}
