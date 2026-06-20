"""
Post-call bug analysis.

Reads every transcript in transcripts/, sends each one to Claude with a
prompt focused on the kinds of issues PGAI cares about (per their example:
things like confirming logically impossible appointments, ignoring stated
constraints, failing to ask for needed info, etc.), and writes out a DRAFT
bug_report.md.

This is explicitly a draft. The task doc is clear that they want useful,
well-described bugs, not a long mechanical checklist — so review this
output by hand, cut anything that's not a real issue, and ideally cross-
check against the actual audio (tone, awkward pauses, etc. won't show up
in a text transcript at all).
"""

import asyncio
import os
from pathlib import Path

from anthropic import AsyncAnthropic
from dotenv import load_dotenv

load_dotenv()

TRANSCRIPTS_DIR = Path(__file__).parent.parent / "transcripts"
OUTPUT_PATH = Path(__file__).parent.parent / "bug_report.md"

ANALYSIS_PROMPT = """You are reviewing a transcript of a phone call between a \
simulated patient (testing bot) and an AI phone agent for a medical practice \
called Pretty Good AI / Athena. Your job is to identify concrete bugs or \
quality issues in the AGENT's behavior only - not the patient bot's behavior.

Look specifically for things like:
- The agent confirming something that should be impossible or invalid (e.g. \
booking a time slot without checking it's valid, agreeing to something \
contradictory)
- The agent ignoring information the patient already gave it
- The agent failing to ask for information it would need (e.g. confirming an \
appointment without ever asking who the patient is)
- The agent giving an answer that doesn't match the question asked
- The agent looping, repeating itself, or failing to recover when the patient \
expresses confusion or correction
- The agent mishandling an interruption or unclear/ambiguous request
- Any other behavior a real patient would find confusing, wrong, or frustrating

For each issue found, output in this exact format:

### Bug: <short title>
**Severity:** High|Medium|Low
**Quote/location:** <quote the relevant line(s) from the transcript>
**Details:** <2-3 sentences: what happened, why it's a problem, what should have happened instead>

If you find no real issues, say so plainly rather than inventing nitpicks. \
Do not flag minor phrasing or punctuation issues - only flag things that \
would actually confuse or mislead a real patient.

Here is the transcript:

---
{transcript}
---
"""


async def analyze_transcript(client: AsyncAnthropic, model: str, transcript_text: str) -> str:
    response = await client.messages.create(
        model=model,
        max_tokens=1024,
        messages=[
            {"role": "user", "content": ANALYSIS_PROMPT.format(transcript=transcript_text)}
        ],
    )
    return "".join(block.text for block in response.content if block.type == "text")


async def main():
    api_key = os.environ["ANTHROPIC_API_KEY"]
    model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
    client = AsyncAnthropic(api_key=api_key)

    transcript_files = sorted(TRANSCRIPTS_DIR.glob("*.txt"))
    if not transcript_files:
        print(f"No transcripts found in {TRANSCRIPTS_DIR}. Run some calls first.")
        return

    sections = ["# Bug Report (DRAFT — review before submitting)\n",
                "Generated from saved transcripts. Each section below is a starting "
                "point — verify against the actual audio recording before finalizing, "
                "and delete anything that isn't a genuine issue.\n"]

    for tf in transcript_files:
        print(f"Analyzing {tf.name}...")
        text = tf.read_text()
        analysis = await analyze_transcript(client, model, text)
        sections.append(f"\n## Call: `{tf.name}`\n\n{analysis}\n")

    OUTPUT_PATH.write_text("\n".join(sections))
    print(f"\nDraft bug report written to {OUTPUT_PATH}")
    print("Review and edit by hand before final submission.")


if __name__ == "__main__":
    asyncio.run(main())
