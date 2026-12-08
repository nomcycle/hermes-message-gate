#!/usr/bin/env python3
"""Compare models as the message gate's judge: quality, speed and cost.

Asks each model about the sample messages in eval_cases.json, with the gate's own prompt and
request code, and prints how many answers match, the time and the cost per answer.

  python3 judge_eval.py --models mistralai/mistral-small-24b-instruct-2501,deepseek/deepseek-v4.1-flash-1017
  python3 judge_eval.py --models decisions:cloudflare/clef-flash --env-file /opt/data/.env
  python3 judge_eval.py --models mistral-small:24b,gemma3:12b --chat-url http://localhost:11434/v1/chat/completions --key-env none

A model name is whatever the server calls the model. It is asked through the OpenAI chat format
(OpenRouter, Ollama, llama.cpp, LM Studio, vLLM, ...). Prefix a name with "decisions:" for an
OpenRouter decision model. Settings come from gate.json (--config for another file); a model that
is already a judge there is asked exactly as configured. The API key, if one is needed, is read
from the environment or --env-file and never printed. Nothing is changed anywhere.
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPENROUTER_PATH = {"chat": "/api/v1/chat/completions", "decisions": "/api/alpha/decisions"}
CAST = {"bot": "Robo", "human": "Alex", "human2": "Sam"}   # stand-in members for the sample messages


def load_plugin():
    """The plugin package this file sits in, whatever its folder is called (message_gate or message-gate)."""
    spec = importlib.util.spec_from_file_location("message_gate", HERE / "__init__.py", submodule_search_locations=[str(HERE)])
    package = importlib.util.module_from_spec(spec)
    sys.modules["message_gate"] = package
    spec.loader.exec_module(package)
    return package


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", required=True, help='comma-separated model names; "decisions:" prefix for decision models')
    parser.add_argument("--config", default=str(HERE / "gate.json"), help="gate settings file (default: gate.json next to this script)")
    parser.add_argument("--cases", default=str(HERE / "eval_cases.json"), help="sample messages (default: eval_cases.json)")
    parser.add_argument("--env-file", help="read the API key from this KEY=value file when it is not in the environment")
    parser.add_argument("--chat-url", help="chat API address (default: the one in the settings)")
    parser.add_argument("--decisions-url", help="Decisions API address (default: the one in the settings)")
    parser.add_argument("--key-env", help='variable holding the API key (default: from the settings); "none" sends no key and no OpenRouter provider rules')
    parser.add_argument("--extra-body", type=json.loads, default={}, help="JSON object of extra request fields, e.g. '{\"reasoning_effort\": \"none\"}'")
    parser.add_argument("--no-json-mode", action="store_true", help="leave out response_format, for servers that reject it")
    parser.add_argument("--timeout", type=float, help="seconds to wait per answer (default: from the settings)")
    parser.add_argument("--max-tokens", type=int, help="answer length limit for chat models (default: from the settings, 200)")
    parser.add_argument("--show-misses", type=int, default=6, help="how many wrong answers to list per model (default 6)")
    return parser.parse_args()


def shared_settings(args: argparse.Namespace) -> dict:
    """gate.json with the command line's choices applied; the API key, if one is used, put in the environment."""
    raw = json.loads(Path(args.config).read_text())
    raw["other_member_names"] = list(CAST.values())
    if args.max_tokens:
        raw["classifier_max_tokens"] = args.max_tokens
    if args.key_env == "none":
        raw.pop("classifier_key_env", None)
        raw.pop("classifier_provider", None)
    elif args.key_env:
        raw["classifier_key_env"] = args.key_env
    key_name = raw.get("classifier_key_env")
    if key_name and not os.environ.get(key_name) and args.env_file:
        for line in Path(args.env_file).read_text().splitlines():
            if line.startswith(key_name + "="):
                os.environ[key_name] = line.split("=", 1)[1].strip()
    if key_name and not os.environ.get(key_name):
        sys.exit(f"{key_name} is not set; export it, pass --env-file, or pass --key-env none for a server without a key")
    return raw


def judge_entry(spec: str, raw: dict, args: argparse.Namespace) -> dict:
    """The settings entry for one model: as configured in gate.json when it is there, else built from the flags."""
    kind, model = ("decisions", spec.split(":", 1)[1]) if spec.startswith("decisions:") else ("chat", spec)
    given_url = args.chat_url if kind == "chat" else args.decisions_url
    configured = raw["classifiers"]
    entry = next((dict(c) for c in configured if (c["kind"], c["model"]) == (kind, model) and not given_url), None)
    if entry is None:
        same_kind = next((c["url"] for c in configured if c["kind"] == kind), None)
        # No address of this kind anywhere: OpenRouter's, on the configured host (matters for regional keys).
        url = given_url or same_kind or configured[0]["url"].split("/api/")[0] + OPENROUTER_PATH[kind]
        entry = {"kind": kind, "model": model, "url": url}
    if args.key_env == "none":
        entry.pop("key_env", None)
    if args.extra_body:
        entry["extra_body"] = {**entry.get("extra_body", {}), **args.extra_body}
    if args.no_json_mode:
        entry["json_mode"] = False
    if args.timeout:
        entry["timeout_seconds"] = args.timeout
    return entry


def build_cases(path: str, self_name: str) -> list[tuple[list[str], str, bool, str]]:
    names = {"self": self_name, **CAST}
    cases = []
    for case in json.loads(Path(path).read_text())["cases"]:
        recent = [text.format(**names) + (f" (answered by {self_name})" if kind == "seen" else f" (not shown to {self_name})")
                  for entry in case.get("recent", []) for kind, text in entry.items()]
        cases.append((recent, case["message"].format(**names), case["from"] == "bot", case["want"]))
    return cases


def main() -> None:
    args = parse_args()
    plugin = load_plugin()
    plugin.logger.disabled = True
    raw = shared_settings(args)
    cases = build_cases(args.cases, raw["self_names"][0])
    print(f"{len(cases)} sample messages; provider rules: {json.dumps(raw.get('classifier_provider', {}))}\n")
    rows = []
    for spec in [m.strip() for m in args.models.split(",") if m.strip()]:
        settings = plugin.config.parse({**raw, "classifiers": [judge_entry(spec, raw, args)]})
        replies: list[dict] = []

        def recording_post(judge, body):
            replies.append(plugin.judge.post_json(judge, body))
            return replies[-1]

        panel = plugin.judge.Panel(settings.judges, settings.name, settings.other_member_names, recording_post)
        right, failed, misses, start = 0, 0, [], time.monotonic()
        for recent, line, is_bot, want in cases:
            try:
                got = "respond" if panel.ask(recent, line, is_bot, False).respond else "hold"
            except Exception:
                got, failed = "no answer", failed + 1
            if got == want:
                right += 1
            else:
                misses.append(f"      wanted {want}, got {got}: {line}")
        seconds = (time.monotonic() - start) / len(cases)
        costs = [r["usage"]["cost"] for r in replies if isinstance(r.get("usage", {}).get("cost"), (int, float))]
        per_1000 = f"${1000 * sum(costs) / len(costs):.4f}" if costs else "not reported"
        servers = ", ".join(f"{name} x{count}" for name, count in
                            collections.Counter(str(r.get("provider") or "not reported") for r in replies).items())
        rows.append((spec, f"{right} of {len(cases)}", str(failed), f"{seconds:.1f} s", per_1000, servers, misses))
    width = max(len(row[0]) for row in rows)
    print(f"{'model':{width}}  right      no answer  time/answer  cost per 1000  servers")
    for spec, score, failed, seconds, cost, servers, _ in rows:
        print(f"{spec:{width}}  {score:9}  {failed:9}  {seconds:11}  {cost:13}  {servers}")
    for spec, *_, misses in rows:
        if misses and args.show_misses:
            print(f"\n{spec}: wrong or missing answers")
            print("\n".join(misses[:args.show_misses]))
    print('\n"no answer" means the request failed or the reply was not a clear respond/hold; the gate holds such messages.')


if __name__ == "__main__":
    main()
