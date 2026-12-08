"""Shared by the tests: the test settings and a stand-in for Hermes's message event."""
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
ROOM = RAW["rooms"][0]
SEAN, VAUGHN = RAW["humans"]
BOT = RAW["bots"][0]


def event(sender, text, room=ROOM, mention=False, reply_to=None, thread=None, mention_other=None):
    raw = {"body": text + (" @pup" if mention else "")}
    if mention_other:
        raw["m.mentions"] = {"user_ids": [mention_other]}
    if thread:
        raw["m.relates_to"] = {"rel_type": "m.thread", "event_id": thread}
    return SimpleNamespace(text=text, user_id=sender, user_name=sender.split(":")[0], raw_message=raw,
                           source=SimpleNamespace(chat_id=room), reply_to_author_id=reply_to,
                           channel_context=None, reply_expected=None)
