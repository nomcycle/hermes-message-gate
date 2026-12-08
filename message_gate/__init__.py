"""message-gate: a gate in front of a Hermes agent's main model, for chosen Matrix rooms.

For every message in a gated room it decides: pass (the agent sees it now, with the messages held
so far) or hold (kept, and handed over with the next message that passes). See README.md.

This file is the only one that knows Hermes: it turns Hermes's event into a Message, applies the
gate's Outcome to the event, and registers the hook. The rules are in gate.py, the text rules in
addressing.py, the judge models in judge.py, the settings in config.py.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from .config import Settings, load
from .gate import AskJudge, Gate, Message
from .judge import Panel

logger = logging.getLogger("hermes_plugins.message_gate")


def message_from(event) -> Message:
    content = event.raw_message or {}
    relates = content.get("m.relates_to") or {}
    return Message(
        room_id=event.source.chat_id,
        thread_id=relates.get("event_id") if relates.get("rel_type") == "m.thread" else None,
        sender=event.user_id, sender_name=event.user_name or "", text=event.text or "",
        content=content, reply_to_author_id=event.reply_to_author_id)


def build_hook(settings: Settings, ask_judge: AskJudge):
    """The pre_gateway_dispatch handler: None lets Hermes go on with the message, "skip" drops it."""
    gate = Gate(settings, ask_judge)

    async def on_pre_gateway_dispatch(event=None, **_):
        sender = getattr(event, "user_id", None)
        try:
            if event is None or not gate.covers(event.source.chat_id, sender):
                return None
            outcome = await gate.handle(message_from(event))
            if not outcome.passed:
                return {"action": "skip", "reason": f"message-gate: {outcome.reason}"}
            if outcome.context:
                event.channel_context = outcome.context
            if not outcome.mentions_agent and event.reply_expected is None:
                event.reply_expected = False   # lets a bare [SILENT] reply stay silent
            return None
        except Exception:
            # A broken gate must not let bot messages through unchecked.
            from_bot = sender in settings.bots
            logger.exception("message-gate: error; %s", "dropping bot message" if from_bot else "passing human message")
            return {"action": "skip", "reason": "message-gate error"} if from_bot else None

    return on_pre_gateway_dispatch


def register(ctx) -> None:
    """Called by Hermes at start. Wrong settings stop the plugin here, with the reason in the log."""
    settings = load(os.environ.get("MESSAGE_GATE_CONFIG") or Path(__file__).parent / "gate.json")
    panel = Panel(settings.judges, settings.name, settings.other_member_names)
    ctx.register_hook("pre_gateway_dispatch", build_hook(settings, panel.ask))
    logger.info("message-gate: loaded for %d room(s), bot cap %d, judges %s", len(settings.rooms),
                settings.bot_rounds_cap, ", ".join(judge.model for judge in settings.judges) or "none")
