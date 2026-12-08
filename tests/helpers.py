"""Shared by the tests: the test settings and a stand-in for Hermes's message event.

The cast: the agent is "max". "otto" is another AI agent, Alice and Bob are people, and "maxine"
is a member whose name begins like the agent's.
"""
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))
from message_gate import config  # noqa: E402

logging.getLogger("hermes_plugins.message_gate").addHandler(logging.NullHandler())   # keep test output quiet
RAW = json.loads((Path(__file__).parent / "gate.test.json").read_text())
SETTINGS = config.parse(RAW)
ROOM, SECOND_ROOM = RAW["rooms"]
ALICE, BOB = RAW["humans"]
OTTO = RAW["bots"][0]
MAX = RAW["self_id"]


def event(sender, text, room=ROOM, mentions=(), reply_to=None, thread=None):
    """A message as Hermes hands it to the plugin. `mentions` are the Matrix IDs of mention pills."""
    raw = {"body": text}
    if mentions:
        raw["m.mentions"] = {"user_ids": list(mentions)}
    if thread:
        raw["m.relates_to"] = {"rel_type": "m.thread", "event_id": thread}
    return SimpleNamespace(text=text, user_id=sender, user_name=sender.split(":")[0].lstrip("@"), raw_message=raw,
                           source=SimpleNamespace(chat_id=room), reply_to_author_id=reply_to,
                           channel_context=None, reply_expected=None)
