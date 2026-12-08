"""The gate: for one message, pass it to the agent now or hold it for later.

Order of the rules (the cap comes before anything a model decides, so a bot loop always ends):
  1. a slash command passes
  2. a bot message is held once `bot_rounds_cap` bot messages in a row have passed in the room
  3. a mention of the agent passes; so does a person's reply to one of its messages
  4. a message that mentions only others, or opens with another member's name, is held
  5. a person's message that names the agent passes
  6. the judge decides; without a clear answer the message is held
"""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Callable

from .addressing import Addressing
from .config import Settings
from .judge import Verdict

logger = logging.getLogger("hermes_plugins.message_gate")
HELD_HEADER = ("[Earlier messages in this conversation that you have not seen yet. "
               "They are context only, not requests to you.]")
# Why a message passed -> what the agent is told about it. Commands pass without a note.
MENTION, HUMAN_REPLY, HUMAN_NAMES, JUDGED, COMMAND = "mention", "human reply", "human names this agent", "judge", "command"
NOTE = {
    MENTION: ("it mentions you", "Answer it."),
    HUMAN_REPLY: ("a person replied to one of your messages", "Answer it."),
    HUMAN_NAMES: ("a person named you in it", "Answer it."),
    JUDGED: ("it looks meant for you although it does not mention you",
             "Answer it if it needs an answer from you; if it does not, reply exactly [SILENT]."),
}
AskJudge = Callable[[list[str], str, bool, bool], Verdict]   # blocking; raises when no judge answers


@dataclass(frozen=True)
class Message:
    room_id: str
    thread_id: str | None
    sender: str
    sender_name: str
    text: str
    content: dict                    # the Matrix event content (body, m.mentions, ...)
    reply_to_author_id: str | None

    @property
    def line(self) -> str:
        return f"[{self.sender_name or self.sender}] {self.text}"


@dataclass(frozen=True)
class Outcome:
    passed: bool
    reason: str
    context: str | None = None       # for a pass: the gate's note and the held messages
    mentions_agent: bool = False


@dataclass
class Conversation:
    """What the gate remembers about one room or thread. In memory only."""
    held: deque[str]
    recent: deque[str] = field(default_factory=lambda: deque(maxlen=8))   # for the judge
    bot_rounds: int = 0              # counted on the room's entry, for the room and all its threads


class Gate:
    def __init__(self, settings: Settings, ask_judge: AskJudge) -> None:
        self.settings, self.ask_judge = settings, ask_judge
        self.addressing = Addressing(settings.self_id, settings.self_names, settings.other_member_names)
        self.conversations: dict[tuple[str, str | None], Conversation] = defaultdict(
            lambda: Conversation(held=deque(maxlen=settings.held_max_messages)))

    def covers(self, room_id: str, sender: str) -> bool:
        """Other rooms and unlisted senders are left to Hermes."""
        return room_id in self.settings.rooms and (sender in self.settings.bots or sender in self.settings.humans)

    async def handle(self, message: Message) -> Outcome:
        from_bot = message.sender in self.settings.bots
        here = self.conversations[(message.room_id, message.thread_id)]
        room = self.conversations[(message.room_id, None)]
        if not from_bot:
            room.bot_rounds = 0
        passed, reason = await self.decide(message, from_bot, here, room)
        here.recent.append(f"{message.line} ({'answered by' if passed else 'not shown to'} {self.settings.name})")
        logger.info("message-gate: %s from %s (%s)", "pass" if passed else "hold", message.sender, reason)
        if not passed:
            here.held.append(message.line)
            if here is not room:
                room.held.append(f"(in a thread) {message.line}")
            return Outcome(False, reason)
        if from_bot:
            room.bot_rounds += 1
        context = "\n\n".join(filter(None, [self.note(reason, message.room_id), self.hand_over(here)]))
        return Outcome(True, reason, context or None, self.addressing.mentions_self(message.content))

    async def decide(self, message: Message, from_bot: bool, here: Conversation, room: Conversation) -> tuple[bool, str]:
        text, who, cap = message.text, self.addressing, self.settings.bot_rounds_cap
        is_reply_to_self = message.reply_to_author_id == self.settings.self_id
        if text.startswith("/"):
            return True, COMMAND
        if from_bot and room.bot_rounds >= cap:
            return False, f"bot cap of {cap} rounds reached"
        if who.mentions_self(message.content):
            return True, MENTION
        if not from_bot and is_reply_to_self:
            return True, HUMAN_REPLY
        if who.mentions_only_others(message.content, text):
            return False, "addressed to someone else"
        if other := who.opens_with_other(text):
            return False, f"addressed to {other}"
        if not from_bot and who.names_self(text):
            return True, HUMAN_NAMES
        try:
            verdict = await asyncio.to_thread(self.ask_judge, list(here.recent), message.line, from_bot, is_reply_to_self)
        except Exception:
            return False, "no judge answered"
        return verdict.respond, f"{JUDGED}: {verdict}"

    def note(self, reason: str, room_id: str) -> str:
        """What the agent is told with a passed message: why it got it and how turns work here."""
        kind = reason.split(":")[0]
        if kind not in NOTE:
            return ""
        why, expected = NOTE[kind]
        note = f"[Note from the message gate, not from a person. You are getting this message because {why}. {expected}"
        if agents := self.settings.agents_in(room_id):
            note += (f"\nOther AI agents in this room: {', '.join(agents)}. An agent is only handed your message when "
                     "you mention it by that full ID. So mention the agent you want an answer from, and mention no "
                     f"agent when the exchange is finished. After {self.settings.bot_rounds_cap} agent messages in a "
                     "row the gate pauses the exchange until a person writes.")
        return note + "]"

    def hand_over(self, conversation: Conversation) -> str:
        """The held messages of a conversation, as context for the message that passes; empties the list."""
        if not conversation.held:
            return ""
        held = "\n".join(conversation.held)[-self.settings.held_max_chars:]
        conversation.held.clear()
        return f"{HELD_HEADER}\n{held}"
