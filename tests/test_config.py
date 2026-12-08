import copy
import tempfile
import unittest

from helpers import RAW, SETTINGS
from message_gate import config


def changed(**changes):
    raw = copy.deepcopy(RAW)
    for key, value in changes.items():
        if value is None:
            raw.pop(key, None)
        else:
            raw[key] = value
    return raw


class SettingsTest(unittest.TestCase):
    def test_values_are_read(self):
        self.assertEqual((SETTINGS.name, SETTINGS.bot_rounds_cap, len(SETTINGS.judges)), ("pup", 3, 2))

    def test_judge_gets_shared_key_timeout_and_provider_rules(self):
        judge = SETTINGS.judges[0]
        self.assertEqual((judge.key_env, judge.timeout_seconds, judge.max_tokens, judge.json_mode),
                         ("OPENROUTER_API_KEY", 8, 200, True))
        self.assertEqual(judge.extra_body, {"provider": RAW["classifier_provider"]})

    def test_local_judge_needs_no_key_and_no_provider(self):
        local = {"kind": "chat", "model": "m", "url": "http://localhost:11434/v1/chat/completions",
                 "extra_body": {"think": False}, "json_mode": False, "timeout_seconds": 20}
        judge = config.parse(changed(classifiers=[local], classifier_key_env=None, classifier_provider=None)).judges[0]
        self.assertEqual((judge.key_env, judge.extra_body, judge.json_mode, judge.timeout_seconds),
                         ("", {"think": False}, False, 20))

    def test_empty_key_env_on_a_judge_keeps_the_shared_key_away(self):
        judge = config.parse(changed(classifiers=[{**RAW["classifiers"][0], "key_env": ""}])).judges[0]
        self.assertEqual(judge.key_env, "")

    def test_room_bots_names_the_agents_of_one_room(self):
        settings = config.parse(changed(room_bots={"!a:x": ["@one:x"]}))
        self.assertEqual((settings.agents_in("!a:x"), settings.agents_in("!b:x")), (("@one:x",), SETTINGS.bots))

    def test_wrong_settings_are_refused_with_the_reason(self):
        cases = {
            "missing rooms": changed(rooms=None),
            "unknown bot_round_cap": changed(bot_round_cap=3),
            "bot_rounds_cap has the wrong type": changed(bot_rounds_cap="3"),
            "kind must be one of": changed(classifiers=[{**RAW["classifiers"][0], "kind": "oracle"}]),
            "url must start with": changed(classifiers=[{**RAW["classifiers"][0], "url": "localhost:11434"}]),
            "classifiers[0]: unknown timeout": changed(classifiers=[{**RAW["classifiers"][0], "timeout": 5}]),
            "self_id must be a Matrix ID": changed(self_id="pup"),
        }
        for expected, raw in cases.items():
            with self.subTest(expected), self.assertRaises(config.SettingsError) as refused:
                config.parse(raw)
            self.assertIn(expected, str(refused.exception))

    def test_load_names_the_file_in_the_error(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            file.write("{not json")
            file.flush()
            with self.assertRaises(config.SettingsError) as refused:
                config.load(file.name)
        self.assertIn(file.name, str(refused.exception))


if __name__ == "__main__":
    unittest.main()
