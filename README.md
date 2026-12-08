# message-gate: a gate in front of a Hermes agent in Matrix rooms

A plugin for [Hermes Agent](https://github.com/NousResearch/hermes-agent). In the rooms you choose,
it looks at every incoming message before the agent's main model does and decides one of two things:

- **pass**: the agent sees the message now, together with the messages held back so far
- **hold**: the agent does not see it now; it is kept and handed over with the next message that passes

It exists to solve three problems of an agent in a shared room, especially one with a second agent:

- Two agents that answer each other without a mention never stop. Telling them to "stay silent"
  does not work, because an agent that decides to say nothing still posts something.
- Requiring a mention stops the loop, but then the agent never sees the rest of the conversation.
- Letting the agent read everything costs a full model turn per message.

With the gate, people can talk to the agent without `@`, it stays quiet on banter, it knows what was
said when it does answer, and a loop between bots ends after a fixed number of rounds.

Tested on Hermes v0.22.2 with the Matrix adapter. It reads Matrix fields (`m.mentions`,
`m.relates_to`), so it is Matrix only.

## How it decides

In this order, for a message in a gated room from a listed sender:

1. A slash command passes.
2. Bots may get at most `bot_rounds_cap` messages through in a row (default 3), counted for the
   room with all its threads. Any message from a human in the room resets the count. This is plain
   code, so it holds whatever any model does.
3. A message that mentions the agent (`@name` or a mention pill) passes, from a human or a bot;
   for a bot the limit in rule 2 still applies. A human's reply to one of its messages passes too.
4. A message that opens with another member's name ("Alice: ..."), or mentions other members
   without naming the agent, is held.
5. A human message that names the agent anywhere passes.
6. Everything else goes to a small, cheap model, the judge. It answers "respond" or "hold". The
   judge sees the last eight messages, marked with whether the agent answered them. The models in
   `classifiers` are asked in order; if none gives a clear answer, the message is held.

With every message that passes, the agent gets a short note from the gate: why it got the message,
which other agents are in the room, and that another agent is only handed its reply when it
mentions that agent by full ID. Without this, agents answer each other without a mention and wonder
why nothing comes back.

Messages in other rooms, and from senders that are not listed, are not touched.

If the plugin itself fails on a message, a bot's message is dropped and a human's message passes.

## What you need

- Hermes with the Matrix platform, and its data folder (the one with `config.yaml` and `.env`).
- A judge model: any server that speaks the OpenAI chat format (`/v1/chat/completions`). That can
  be a hosted one (OpenRouter with its key in Hermes' `.env`, as in the example settings) or one
  you run yourself (Ollama, llama.cpp, LM Studio, vLLM and others; no key needed). See
  "Using a model you host".
- Python 3.10 or newer for the tests and the comparison tool. No extra packages.

## Install

```bash
git clone <this repo> && cd hermes-message-gate     # on the machine that runs Hermes
./tests/run.sh                       # optional: offline tests, should end with OK
sudo ./install.sh /srv/hermes        # your Hermes data folder
```

`install.sh` copies the files to `<data folder>/plugins/message-gate` and creates `gate.json` from
the example if you have none. It does not enable anything. Then:

1. Edit `gate.json` (see Settings).
2. Enable the plugin: `hermes plugins enable message-gate`. With Docker:
   `docker exec -u <uid that owns the data folder> <container> hermes plugins enable message-gate`.
3. Restart Hermes. Mention your agent once in a gated room and look in `logs/gateway.log` for
   `message-gate: pass from ...`. Do not go on until you see that line.
4. Add the room to `MATRIX_FREE_RESPONSE_ROOMS` in `.env` and restart Hermes. From now on the gate
   decides in that room.

Step 3 before step 4 matters. A free-response room without a working gate lets every message
through, including another bot's, which is the loop this plugin is meant to prevent. Check for the
log line again after every Hermes upgrade.

## Settings (`gate.json`)

| Key | Meaning |
|---|---|
| `self_id`, `self_names` | Your agent's Matrix ID and the names people call it. |
| `rooms` | Room IDs the gate covers. |
| `humans` | Matrix IDs of the people whose messages are gated. They also need to be in Hermes' `MATRIX_ALLOWED_USERS`. |
| `bots` | Matrix IDs of other agents. Their messages count toward the cap. |
| `room_bots` | Optional. Per room ID, the agents that are in that room, for the note the agent gets. Without it, all of `bots` are named. |
| `other_member_names` | Names of the other members as they appear in chat. Used for rule 4 and told to the judge. |
| `bot_rounds_cap` | How many bot messages may pass in a row. |
| `held_max_messages`, `held_max_chars` | How much held text is kept and handed over. |
| `classifiers` | The judge models, asked in order. Each has `kind`, `model` and `url`. `kind` is `chat` (any server with the OpenAI chat format) or `decisions` (OpenRouter Decisions API). Optional per judge: `key_env`, `timeout_seconds`, `extra_body`, `json_mode` (see below). |
| `classifier_provider` | Optional, OpenRouter only. Provider rules sent with every judge request, for example `{"zdr": true, "data_collection": "deny", "sort": "price"}`. Leave it out for other servers. |
| `classifier_key_env` | Optional. Name of the environment variable that holds the API key. Without it, or when the variable is empty, no key is sent. |
| `classifier_timeout_seconds`, `classifier_max_tokens` | Limits for one judge request. |

If your OpenRouter key is limited to a region, use the regional address in `url`, for example
`https://us.openrouter.ai/api/v1/chat/completions`.

The plugin reads `gate.json` when Hermes starts, so restart Hermes after a change.

The settings are checked at start. A missing key, a wrong type or a key the plugin does not know
(a typo) stops the plugin from loading, and the log says which one. After every change, look for
the line `message-gate: loaded for ...` in the log: a free-response room without a loaded gate
lets every message through to the agent.

### Using a model you host

The judge can be any server with the OpenAI chat format. Put its address and the name it gives
the model in `classifiers`, and leave out `classifier_provider` and `classifier_key_env`:

```json
"classifier_timeout_seconds": 20,
"classifiers": [
  {"kind": "chat", "model": "mistral-small:24b", "url": "http://localhost:11434/v1/chat/completions"}
]
```

Usual addresses (check your own setup): Ollama `http://localhost:11434/v1/chat/completions`,
llama.cpp's `llama-server` on port 8080, LM Studio on 1234, vLLM on 8000, each with the same path.
If Hermes runs in a container, `localhost` is the container itself; use the host's address.

Optional settings per judge, for the ways engines differ:

| Key | Use |
|---|---|
| `key_env` | This judge's own key variable, when it differs from `classifier_key_env`. |
| `timeout_seconds` | This judge's own time limit. A local model that has to load first needs more than a hosted one. |
| `extra_body` | Extra fields added to the request as they are, for whatever your engine needs: switching a model's thinking off, sampling options, and for OpenRouter `{"provider": {...}}` on that judge only. |
| `json_mode` | `false` leaves out `response_format: {"type": "json_object"}`, for a server that rejects it. The prompt still asks for JSON, and the answer is found even inside a code fence or after other text. |

You can mix them. This asks a local model first and a hosted one when it fails or is too slow:

```json
"classifier_key_env": "OPENROUTER_API_KEY",
"classifiers": [
  {"kind": "chat", "model": "mistral-small:24b", "url": "http://localhost:11434/v1/chat/completions", "key_env": "", "timeout_seconds": 10},
  {"kind": "chat", "model": "mistralai/mistral-small-24b-instruct-2501", "url": "https://openrouter.ai/api/v1/chat/completions",
   "extra_body": {"provider": {"data_collection": "deny"}}}
]
```

Things to know with a local judge:

- Every message that reaches the judge waits for it before your agent starts. If one GPU serves
  both the agent and the judge, let the server handle two requests at once (llama.cpp
  `--parallel`, Ollama `OLLAMA_NUM_PARALLEL`), or the judge waits behind a long agent reply. When
  the time limit runs out, the message is held.
- A model that thinks before it answers can use up `classifier_max_tokens` (200) and return
  nothing. Switch thinking off through `extra_body` or raise the limit.
- Small models judge worse. Measure yours with `judge_eval.py` before you rely on it.

The local setups above were tested against a stand-in server only, not against each engine.

## Choosing the judge: `judge_eval.py`

The judge decides how the gate feels, so test candidates before you pick. The tool asks each model
about the sample messages in `eval_cases.json`, using the gate's own prompt and request code, and
prints how many answers match, the time per answer and the cost, where the server reports one.

```bash
export OPENROUTER_API_KEY=...        # or: --env-file /path/to/hermes/.env
python3 message_gate/judge_eval.py --config /path/to/your/gate.json --models mistralai/mistral-small-24b-instruct-2501,deepseek/deepseek-v4.1-flash-1017,decisions:cloudflare/clef-flash
```

- A model name is whatever the server calls the model (on OpenRouter, the model ID). Put
  `decisions:` in front of an OpenRouter decision model.
- A model you host: `python3 judge_eval.py --models mistral-small:24b,gemma3:12b --chat-url http://localhost:11434/v1/chat/completions --key-env none`.
  `--key-env none` sends no key and no OpenRouter provider rules. `--extra-body '{...}'`,
  `--no-json-mode` and `--timeout` match the per-judge settings above. Cost and servers show as
  "not reported".
- A model that is already a judge in `gate.json` is asked exactly as configured there.
- Provider rules, addresses and your agent's name come from `gate.json` (`--config` for another file).
- The tool is installed with the plugin. With Docker, run it where the key is:
  `docker exec <container> python3 /opt/data/plugins/message-gate/judge_eval.py --env-file /opt/data/.env --models ...`
- `no answer` counts requests that failed or came back without a clear answer. Reasoning models
  often need a higher `--max-tokens`.

Each request is a few hundred tokens, so a run over ten models costs a few cents at most.

Results from one setup in December 2026 (zero data retention, US region, cheapest server first).
Prices and servers change, so run it yourself.

On the current 25 samples:

| Model | Right | Time per answer | Cost per 1000 |
|---|---|---|---|
| deepseek/deepseek-v4.1-flash-1017 | 23 of 25 | 0.5 s | $0.022 |
| mistralai/mistral-small-24b-instruct-2501 | 21 of 25 | 0.4 s | $0.020 |

Both held the two "open call" samples, where a conversation builds up and someone then asks
"can anyone restart it?" without naming the agent. That is how the judge's rules are written: it
passes what is meant for the agent, not what the agent could help with (see Limits). Mistral also
held a message addressed to both agents and a task handed over by the other agent without a name;
in the gate the first of those never reaches the judge, because a rule passes it.

On an earlier set of 16 samples (the current ones without the build-up cases), more models:

| Model | Right | Time per answer | Cost per 1000 |
|---|---|---|---|
| mistralai/mistral-small-24b-instruct-2501 | 15 of 16 | 0.3 s | $0.020 |
| deepseek/deepseek-v4.1-flash-1017 | 15 of 16 | 1.1 to 2.2 s | $0.013 |
| z-ai/glm-5.3-flash | 15 of 16 | 1.1 s | $0.035 |
| meta-llama/llama-3.1-8b-instruct | 13 of 16 | 0.5 s | $0.008 |
| nvidia/nemotron-3.5-lightning | 13 of 16 | 0.4 s | $0.025 |
| decisions:cloudflare/clef-flash | 12 of 16 | 0.3 s | $0.010 |

The decision models were fast but passed too much: remarks to nobody and messages for other people.

Twenty-five samples is a small set. Add cases from your own room to `eval_cases.json`: `want` is
`respond` or `hold`, `from` is `human` or `bot`, `about` says what the case checks, and `recent`
lists earlier messages, oldest first, as `seen` (answered by the agent) or `held`. Use `{self}`,
`{bot}`, `{human}` and `{human2}` for names.

## What it logs

Everything goes to Hermes's gateway log, each line starting with `message-gate:`.

| Line | Meaning |
|---|---|
| `loaded for 2 room(s), bot cap 3, judges ...` | The plugin started with valid settings. |
| `pass from @alice:example.org (mention)` | One line per message in a gated room: pass or hold, the sender and the rule that decided. |
| `hold from @bot:example.org (bot cap of 3 rounds reached)` | The same, for a held message. |
| `judge <model> said hold in 412 ms` | A judge answered, and how long it took. |
| `judge <model> failed after 8003 ms (TimeoutError)` | A judge gave no clear answer; the next one is asked. |
| `error; dropping bot message` (with a traceback) | The plugin itself failed on a message. |

## How it is built

| File | Does |
|---|---|
| `message_gate/__init__.py` | The only file that knows Hermes: turns its event into a message, applies the result, registers the hook. |
| `message_gate/gate.py` | The order of the rules, what is remembered per room and thread, the note for the agent. |
| `message_gate/addressing.py` | The text rules: who a message mentions, names or opens with. No model, no network. |
| `message_gate/judge.py` | The judge prompt and the requests to the judge models. |
| `message_gate/config.py` | Reads and checks `gate.json`. |
| `message_gate/judge_eval.py`, `eval_cases.json` | The comparison tool and its sample messages. |

The gate gets its settings and its judge handed in, so each part can be tested alone. Python's
standard library only.

## Tests

```bash
./tests/run.sh                 # all
./tests/run.sh -k judge        # the ones whose name contains "judge"
```

Offline and without Hermes: the settings check, the text rules, the judge requests (with a stand-in
and against a server on the same machine), and the gate end to end through the handler Hermes calls.

## Limits

- Held messages and the bot count live in memory. A Hermes restart clears them.
- Held messages are kept per room or thread. One held in a thread is also handed over with the
  next message that passes in the room itself, marked "(in a thread)".
- With the gate on both of two agents, each lets three of the other's messages through, so an
  exchange between them ends after about three rounds until a human writes again.
- The gate only controls its own agent. The other agent needs the same plugin, or its own limit.
- The judge only sees text. It does not see your agent's own replies, only which messages it answered.
- Every judged message is sent to the judge model's provider. Set `classifier_provider` to match
  your privacy rules, or point `classifiers` at a model you host.
- A wrongly held message is not lost; it arrives with the next one that passes. A mention always
  gets through.
- The agent does not join in on its own. When people talk among themselves and then ask the room
  ("can anyone restart it?"), the judge holds that, because nobody addressed the agent. The agent
  gets the whole build-up, in order, as soon as someone names or mentions it.

## Uninstall

Remove the room from `MATRIX_FREE_RESPONSE_ROOMS`, run `hermes plugins disable message-gate`, restart
Hermes, then remove the plugin folder.

## License

MIT. See `LICENSE`.
