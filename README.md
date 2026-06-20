# PGAI Voice Bot — AI Engineering Challenge

An automated voice bot that calls Pretty Good AI's test line
(`+1-805-439-8008`), plays a realistic "patient" persona across a variety of
scenarios, and records/transcribes the conversation for bug analysis.

## How it works (short version)

A Python server answers Twilio's outbound-call webhook and opens a
bidirectional audio stream. The PGAI agent's speech is transcribed live via
Deepgram; each finished utterance is sent to Claude (playing an in-character
patient persona) to decide what to say next; that reply is synthesized via
ElevenLabs and streamed back into the call. Every call is saved as a full
transcript plus separate and mixed audio tracks. See `ARCHITECTURE.md` for
the full reasoning behind these choices.

## Setup

### 1. Install dependencies

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Get your API keys / accounts

You'll need accounts for:

- **Twilio** — [twilio.com/try-twilio](https://www.twilio.com/try-twilio). Buy a phone number with Voice capability (Console → Phone Numbers → Buy a Number). Note your Account SID, Auth Token, and the number you bought.
- **Anthropic** — [console.anthropic.com](https://console.anthropic.com). Generate an API key.
- **Deepgram** — [deepgram.com](https://deepgram.com). Generate an API key.
- **ElevenLabs** — [elevenlabs.io](https://elevenlabs.io). Generate an API key. Pick a voice and note its Voice ID (Voice Library → click a voice → copy ID).

### 3. Configure environment variables

```bash
cp .env.example .env
```

Fill in `.env` with the keys/numbers from step 2. **Never commit `.env`** (it's already in `.gitignore`).

### 4. Expose your local server with ngrok

Twilio needs a public URL to reach your machine.

```bash
# one-time setup
# sign up at ngrok.com, then:
ngrok config add-authtoken <your-token>

# each time you start a session:
ngrok http 8000
```

Copy the `https://xxxx.ngrok-free.app` URL ngrok gives you into `.env` as `PUBLIC_BASE_URL`.

> Note: free ngrok URLs change every time you restart ngrok. Update `PUBLIC_BASE_URL` in `.env` and restart the server whenever the ngrok URL changes.

### 5. Run the server

```bash
uvicorn server:app --host 0.0.0.0 --port 8000
```

Leave this running in one terminal. It logs the live conversation as calls happen.

### 6. Place a call

In a second terminal (same venv activated):

```bash
python call_runner.py --list                       # see all available scenarios
python call_runner.py --scenario simple_schedule    # places a real call
```

The bot will call `+1-805-439-8008`, run the scenario, and hang up when
done. Watch the first terminal (server logs) to follow the conversation
live. When the call ends, a transcript lands in `transcripts/` and audio in
`recordings/`.

### 7. Run multiple calls

Each scenario is one call. To produce the required minimum of 10 calls,
run each scenario at least once:

```bash
for s in simple_schedule reschedule cancel refill_request hours_location \
         insurance_question ambiguous_unclear interruption_barge_in \
         off_topic_confused multiple_requests weekend_edge_case \
         frustrated_repeat_caller; do
  python call_runner.py --scenario "$s"
  sleep 5
done
```

(Run them one at a time rather than in parallel — this single-server setup
isn't built for concurrent calls.)

### 8. Analyze for bugs

After running your calls:

```bash
python analysis/bug_finder.py
```

This reads every transcript in `transcripts/` and asks Claude to flag
likely issues, written out as a draft starting point — review and edit by
hand before finalizing `bug_report.md`, since the most useful bug reports
come from actually listening to the audio, not just reading the transcript.

## Project structure

```
server.py              # FastAPI app: Twilio webhook + Media Stream WebSocket (the live call loop)
call_runner.py          # CLI to place an outbound call for a given scenario
caller_bot/
  persona.py            # Patient personas / scenario definitions
  conversation.py        # Claude-driven dialogue manager
  stt.py                 # Deepgram streaming STT client
  tts.py                 # ElevenLabs streaming TTS client
  audio_utils.py          # mulaw/PCM conversion helpers
analysis/
  bug_finder.py          # Post-call LLM pass that drafts bug candidates from transcripts
recordings/              # Saved audio per call (agent track, bot track, mixed)
transcripts/             # Saved text transcripts per call
ARCHITECTURE.md
bug_report.md
```

## Troubleshooting

- **"Failed to start Deepgram connection"** — check `DEEPGRAM_API_KEY` is correct and you have credit/trial balance remaining.
- **Call connects but bot says nothing** — check `PUBLIC_BASE_URL` in `.env` matches your *current* ngrok URL exactly (no trailing slash), and that the server was restarted after changing it.
- **Bot talks over the agent / bad turn-taking** — this is the main thing worth tuning; see `ARCHITECTURE.md` for the relevant Deepgram endpointing settings in `caller_bot/stt.py`.
- **Twilio trial account errors calling the PGAI number** — trial accounts can only call verified numbers; you likely need to add a payment method to upgrade out of trial mode.
