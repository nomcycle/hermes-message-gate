"""The judge: small models that answer one question about a message, "respond" or "hold"."""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .config import Judge

logger = logging.getLogger("hermes_plugins.message_gate")
CLIENT_NAME = "hermes-message-gate/0.10"   # OpenRouter's front door rejects Python's default client name
RULES = """You are a gate in front of an AI agent called "{name}" in a group chat with humans and
another AI agent. Decide whether {name} should answer the NEW MESSAGE now. The default is "hold".

Answer "respond" only when the new message is meant for {name}:
- it addresses {name} by name, or
- it asks {name} a question or asks {name} to do something, or
- it directly continues an exchange with {name}: the messages just before it were answered by
  {name}, and it follows up on that (a follow-up question, an answer to what {name} asked).

Answer "hold" for everything else, for example:
- a remark or statement to nobody in particular, even when {name} could say something about it
- a message that names or addresses another member
- only an emoji, a laugh, thanks, an acknowledgement, a greeting, a sign-off or banter
- a message from the other AI agent that neither asks {name} a direct question nor hands it a task
When unsure, answer "hold".

Other members of the chat are called: {others}. A message that starts with one of those names, or
is addressed to one of them, is for them and not for {name}, unless it also names {name}.

In RECENT MESSAGES, "(answered by {name})" marks messages {name} saw and answered; "(not shown to
{name})" marks messages that were held back."""
CHOICES = {
    "respond": 'The new message is meant for {name}: it names {name}, asks {name} a question or for an action, '
               'or directly follows up on an exchange with {name}.',
    "hold": 'Anything else: a remark to nobody in particular, talk to or about another member, an emoji, laugh, '
            'thanks, greeting, sign-off or banter, or an unclear case.',
}
JSON_ONLY = '\nReply with JSON only: {"decision": "respond"} or {"decision": "hold"}'
DECISION_IN_TEXT = re.compile(r'"decision"\s*:\s*"(respond|hold)"')
Post = Callable[[Judge, dict], dict]


class NoVerdict(RuntimeError):
    """No judge gave a clear answer. The gate holds the message."""


@dataclass(frozen=True)
class Verdict:
    respond: bool
    model: str

    def __str__(self) -> str:
        return f"{'respond' if self.respond else 'hold'} ({self.model})"


def post_json(judge: Judge, body: dict) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": CLIENT_NAME}
    if key := os.environ.get(judge.key_env):
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(judge.url, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(request, timeout=judge.timeout_seconds) as response:
        return json.load(response)


def ask_chat(judge: Judge, rules: str, name: str, question: str, post: Post) -> str:
    """Any server with the OpenAI chat format. Engines wrap the JSON differently (a code fence,
    reasoning text before it), so the decision is searched for in the reply; the last one counts."""
    json_mode = {"response_format": {"type": "json_object"}} if judge.json_mode else {}
    reply = post(judge, {
        "model": judge.model, "temperature": 0, "max_tokens": judge.max_tokens, **json_mode,
        "messages": [{"role": "system", "content": rules + JSON_ONLY}, {"role": "user", "content": question}],
        **judge.extra_body})
    found = DECISION_IN_TEXT.findall(reply["choices"][0]["message"].get("content") or "")
    return found[-1] if found else "unclear"


def ask_decisions(judge: Judge, rules: str, name: str, question: str, post: Post) -> str:
    """OpenRouter's Decisions API: a typed choice, no text generation."""
    criteria = {choice: text.format(name=name) for choice, text in CHOICES.items()}
    reply = post(judge, {
        "model": judge.model, "state": question,
        "questions": {"gate": {"type": "choice", "instructions": rules, "criteria": criteria}},
        **judge.extra_body})
    return reply["answers"]["gate"]["choice"]


ASK = {"chat": ask_chat, "decisions": ask_decisions}


class Panel:
    """The configured judges, asked in order until one gives a clear answer."""

    def __init__(self, judges: tuple[Judge, ...], name: str, others: tuple[str, ...], post: Post = post_json) -> None:
        self.judges, self.name, self.post = judges, name, post
        self.rules = RULES.format(name=name, others=", ".join(others))

    def ask(self, recent: list[str], line: str, sender_is_bot: bool, is_reply_to_self: bool) -> Verdict:
        """Blocking. Raises NoVerdict when every judge fails or is unclear."""
        question = "\n".join([
            "RECENT MESSAGES (oldest first):", *(recent or ["(none)"]), "",
            f"NEW MESSAGE (from {'the other AI agent' if sender_is_bot else 'a human'}; "
            f"direct reply to a message of {self.name}: {'yes' if is_reply_to_self else 'no'}):",
            line])
        for judge in self.judges:
            started = time.monotonic()
            try:
                answer = ASK[judge.kind](judge, self.rules, self.name, question, self.post)
            except Exception as problem:
                answer = type(problem).__name__ + (f" {problem.code}" if hasattr(problem, "code") else "")
            milliseconds = round(1000 * (time.monotonic() - started))
            if answer in ("respond", "hold"):
                logger.info("message-gate: judge %s said %s in %d ms", judge.model, answer, milliseconds)
                return Verdict(answer == "respond", judge.model)
            logger.warning("message-gate: judge %s failed after %d ms (%s)", judge.model, milliseconds, answer)
        raise NoVerdict("no judge answered")
