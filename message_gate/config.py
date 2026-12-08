"""Settings: read gate.json once, check it, and give the rest of the plugin plain values."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

NUMBER = (int, float)
REQUIRED = {"self_id": str, "self_names": list, "rooms": list, "humans": list, "bots": list,
            "other_member_names": list, "bot_rounds_cap": int, "held_max_messages": int,
            "held_max_chars": int, "classifier_timeout_seconds": NUMBER, "classifiers": list}
OPTIONAL = {"room_bots": dict, "classifier_key_env": str, "classifier_max_tokens": int, "classifier_provider": dict}
JUDGE_REQUIRED = {"kind": str, "model": str, "url": str}
JUDGE_OPTIONAL = {"key_env": str, "timeout_seconds": NUMBER, "extra_body": dict, "json_mode": bool}
JUDGE_KINDS = ("chat", "decisions")


class SettingsError(ValueError):
    """gate.json is missing something, has a wrong type or a key the plugin does not know."""


@dataclass(frozen=True)
class Judge:
    """One judge model, with everything a request to it needs."""
    kind: str             # "chat": OpenAI chat format; "decisions": OpenRouter Decisions API
    model: str
    url: str
    key_env: str          # name of the variable holding its API key; "" sends no key
    timeout_seconds: float
    max_tokens: int
    json_mode: bool       # False leaves out response_format, for servers that reject it
    extra_body: dict      # added to every request as it is


@dataclass(frozen=True)
class Settings:
    self_id: str
    self_names: tuple[str, ...]
    rooms: frozenset[str]
    humans: frozenset[str]
    bots: tuple[str, ...]
    room_bots: dict[str, tuple[str, ...]]
    other_member_names: tuple[str, ...]
    bot_rounds_cap: int
    held_max_messages: int
    held_max_chars: int
    judges: tuple[Judge, ...]

    @property
    def name(self) -> str:
        return self.self_names[0]

    def agents_in(self, room_id: str) -> tuple[str, ...]:
        return self.room_bots.get(room_id, self.bots)


def check_keys(where: str, given: dict, required: dict, optional: dict) -> None:
    if missing := sorted(set(required) - set(given)):
        raise SettingsError(f"{where}: missing {', '.join(missing)}")
    if unknown := sorted(set(given) - set(required) - set(optional)):
        raise SettingsError(f"{where}: unknown {', '.join(unknown)}")
    for key, kind in {**required, **optional}.items():
        if key in given and (not isinstance(given[key], kind) or isinstance(given[key], bool) and kind is not bool):
            raise SettingsError(f"{where}: {key} has the wrong type")


def parse_judge(number: int, raw: dict, shared: dict) -> Judge:
    where = f"classifiers[{number}]"
    check_keys(where, raw, JUDGE_REQUIRED, JUDGE_OPTIONAL)
    if raw["kind"] not in JUDGE_KINDS:
        raise SettingsError(f"{where}: kind must be one of {', '.join(JUDGE_KINDS)}")
    if not raw["url"].startswith(("http://", "https://")):
        raise SettingsError(f"{where}: url must start with http:// or https://")
    provider = shared.get("classifier_provider")
    return Judge(
        kind=raw["kind"], model=raw["model"], url=raw["url"],
        key_env=raw.get("key_env", shared.get("classifier_key_env", "")),
        timeout_seconds=raw.get("timeout_seconds", shared["classifier_timeout_seconds"]),
        max_tokens=shared.get("classifier_max_tokens", 200),
        json_mode=raw.get("json_mode", True),
        extra_body={**({"provider": provider} if provider else {}), **raw.get("extra_body", {})})


def parse(raw: dict) -> Settings:
    check_keys("gate.json", raw, REQUIRED, OPTIONAL)
    if not raw["self_id"].startswith("@") or not raw["self_names"]:
        raise SettingsError("gate.json: self_id must be a Matrix ID (@name:server) and self_names must not be empty")
    return Settings(
        self_id=raw["self_id"], self_names=tuple(raw["self_names"]),
        rooms=frozenset(raw["rooms"]), humans=frozenset(raw["humans"]), bots=tuple(raw["bots"]),
        room_bots={room: tuple(agents) for room, agents in raw.get("room_bots", {}).items()},
        other_member_names=tuple(raw["other_member_names"]),
        bot_rounds_cap=raw["bot_rounds_cap"], held_max_messages=raw["held_max_messages"],
        held_max_chars=raw["held_max_chars"],
        judges=tuple(parse_judge(number, judge, raw) for number, judge in enumerate(raw["classifiers"])))


def load(path: Path) -> Settings:
    try:
        return parse(json.loads(Path(path).read_text()))
    except (OSError, json.JSONDecodeError, SettingsError) as problem:
        raise SettingsError(f"message-gate settings {path}: {problem}") from problem
