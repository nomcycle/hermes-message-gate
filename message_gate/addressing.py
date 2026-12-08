"""Who is a message for? Plain text and mention rules; no model, no network, no memory."""
from __future__ import annotations

import re


def any_of(names) -> str:
    return "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))


class Addressing:
    def __init__(self, self_id: str, self_names: tuple[str, ...], other_names: tuple[str, ...]) -> None:
        self.self_id = self_id
        self.own_names = {name.lower() for name in self_names}
        self.at_own_name = re.compile(rf"(?<!\w)@({any_of(self_names)})\b", re.IGNORECASE)
        self.own_name = re.compile(rf"(?<!\w)({any_of(self_names)})(?!\w)", re.IGNORECASE)
        self.one_opening_name = re.compile(
            rf"\s*(?:and\s+|&\s*)?@?({any_of(self_names + other_names)})(?!\w)[^\w@]*", re.IGNORECASE)

    def mentions_self(self, content: dict) -> bool:
        """A mention pill, the full Matrix ID or @name. `content` is the Matrix event content."""
        text = f"{content.get('body', '')} {content.get('formatted_body', '')}"
        return (self.self_id in mentioned_ids(content) or self.self_id in text
                or self.at_own_name.search(text) is not None)

    def names_self(self, text: str) -> bool:
        """One of the agent's names as a whole word ("pup", not "puppy")."""
        return self.own_name.search(text) is not None

    def mentions_only_others(self, content: dict, text: str) -> bool:
        return bool(mentioned_ids(content)) and not self.mentions_self(content) and not self.names_self(text)

    def opens_with_other(self, text: str) -> str | None:
        """The other member a message opens with, unless the agent is among the opening names.
        "test1: ..." and "@Yeti what about pup?" give the name; "test1 and pup, ..." gives None."""
        opening, position = [], 0
        while (found := self.one_opening_name.match(text, position)) and found.end() > position:
            opening.append(found.group(1))
            position = found.end()
        if not opening or any(name.lower() in self.own_names for name in opening):
            return None
        return opening[0]


def mentioned_ids(content: dict) -> list[str]:
    return (content.get("m.mentions") or {}).get("user_ids") or []
