# Architecture

## How it works

The system is a real-time voice pipeline built around Twilio's Media Streams
API rather than a record-then-transcribe-then-respond batch approach, because
the evaluation explicitly weighs natural turn-taking and conversational pacing
above almost everything else — a batch pipeline (record full agent turn to a
file, transcribe, respond, generate a new audio file, play it) would add
seconds of dead air per turn and immediately fail that bar. Instead,
`call_runner.py` places an outbound call via the Twilio REST API and points
Twilio at our `/twiml` webhook, which opens a bidirectional WebSocket
(`/media-stream`) the moment the call connects. From there, PGAI's agent audio
streams to us in small chunks continuously; we forward those chunks to
Deepgram's streaming STT in real time and rely on Deepgram's endpointing
(silence/utterance-end detection, not a fixed timer) to know the instant the
agent has actually finished a turn. That transcript is handed to a
`ConversationManager`, which calls Claude with the full conversation history
and a per-scenario system prompt defining the patient persona's goal and
personality — Claude decides what the "patient" says next, in character and
in short, phone-natural sentences. That text is streamed to ElevenLabs'
TTS endpoint requesting mu-law 8kHz output directly (matching Twilio's native
format exactly), so audio chunks can be forwarded back into the call with no
resampling step, which keeps the response-to-speech latency as low as
realistically possible on this stack. Every chunk of both sides' audio is
buffered in memory and written to disk as transcripts/recordings once the
call ends, alongside a plain-text transcript built from the same turn history
Claude used to generate replies — so the bug report can point at exact lines.

## Key design choices and why

**Streaming over batching, everywhere.** STT, LLM, and TTS are all used in
their streaming modes specifically to minimize the gap between "agent stops
talking" and "patient bot starts talking," since that gap is the single
biggest driver of whether a call sounds human or robotic.

**Deepgram's `UtteranceEnd` event instead of a fixed silence timeout.** A
fixed timer either cuts off the agent mid-sentence (if too short) or makes
every response noticeably laggy (if too long, to be safe). Endpointing reacts
to actual speech patterns, which is closer to how a real listener knows
someone's done talking.

**Scenario-as-system-prompt instead of a rigid state machine.** Early on, the
alternative was a scripted decision tree per scenario (if agent says X, bot
says Y). That collapses immediately against any unexpected agent response,
and the very first reject criterion is "does this sound like a scripted
benchmark runner." Giving Claude a goal and a personality, plus the live
conversation history, lets the patient bot react to whatever the agent
actually says — including improvising plausible fake details (name, DOB,
pharmacy) consistently within a call — which is what makes the edge-case
scenarios (ambiguous intent, interruptions, off-topic openers) actually
testable instead of pre-scripted.

**Best-effort barge-in via a cancellable TTS task.** If Deepgram detects the
agent has started speaking again while our bot's TTS playback task is still
running, we cancel that task immediately rather than letting both sides talk
over each other indefinitely. This isn't perfect (there's inherent network
latency before we can react), but it's a meaningfully better experience than
no interruption handling at all, and it's directly exercised by the
`interruption_barge_in` scenario.

**In-memory call-state, single call at a time.** This is a take-home, not
production infra — there's no database, no call queue, no horizontal scaling.
`PENDING_CALL_SCENARIOS` is a plain in-process dict, and `call_runner.py`
is meant to be run once per call, sequentially. This was a deliberate
simplicity choice in line with "not looking for production-grade
infrastructure" — the complexity budget went into the live audio pipeline
and persona behavior instead, since that's what's actually being evaluated.

**Mixed-down audio track for easy review.** In addition to separate
agent-only and bot-only `.wav` files, we write one mixed file per call so a
reviewer can listen to the whole conversation in one place without needing
two audio players. (Note: the mix is a simple PCM sum rather than precisely
timestamp-aligned overlap — adequate for following the conversation, not a
broadcast-quality mixdown.)
