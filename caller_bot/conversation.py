"""
Conversation manager: the "brain" of the patient persona.

Holds the running message history for one call and asks Claude what the
patient should say next, given what the PGAI agent just said. Keeps things
short and in-character per the rules baked into the scenario's system prompt.
"""

import logging
from dataclasses import dataclass, field

from anthropic import AsyncAnthropic

from caller_bot.persona import Scenario

logger = logging.getLogger("caller_bot.conversation")


@dataclass
class Turn:
    speaker: str  # "agent" or "patient"
    text: str


@dataclass
class ConversationManager:
    scenario: Scenario
    anthropic_api_key: str
    model: str = "claude-sonnet-4-6"
    history: list[Turn] = field(default_factory=list)
    _client: AsyncAnthropic = field(init=False, repr=False)
    _turn_count: int = 0

    def __post_init__(self):
        self._client = AsyncAnthropic(api_key=self.anthropic_api_key)

    def opening_line(self) -> str:
        self.history.append(Turn("patient", self.scenario.opening_line))
        self._turn_count += 1
        return self.scenario.opening_line

    def record_agent_turn(self, text: str):
        self.history.append(Turn("agent", text))

    def is_done(self) -> bool:
        return self._turn_count >= self.scenario.max_turns

    async def respond_to_agent(self) -> str:
        """Call Claude with the conversation so far, get the patient's next line."""
        messages = []
        for turn in self.history:
            role = "assistant" if turn.speaker == "patient" else "user"
            messages.append({"role": role, "content": turn.text})

        response = await self._client.messages.create(
            model=self.model,
            max_tokens=150,
            system=self.scenario.system_prompt,
            messages=messages,
        )
        text = "".join(
            block.text for block in response.content if block.type == "text"
        ).strip()

        self.history.append(Turn("patient", text))
        self._turn_count += 1
        return text

    def transcript_lines(self) -> list[str]:
        lines = []
        for turn in self.history:
            label = "AGENT" if turn.speaker == "agent" else "PATIENT (bot)"
            lines.append(f"{label}: {turn.text}")
        return lines
