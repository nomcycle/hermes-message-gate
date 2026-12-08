import unittest

from helpers import MAX, OTTO, SETTINGS
from message_gate.addressing import Addressing

WHO = Addressing(SETTINGS.self_id, SETTINGS.self_names, SETTINGS.other_member_names)


class AddressingTest(unittest.TestCase):
    def test_mentions_self(self):
        for name, content, expected in (
            ("@name in the text", {"body": "hey @max"}, True),
            ("@name in another case", {"body": "hey @Max"}, True),
            ("a mention pill", {"body": "hey", "m.mentions": {"user_ids": [MAX]}}, True),
            ("the full ID in the text", {"body": f"ask {MAX} about it"}, True),
            ("the full ID in the formatted text only", {"body": "ask max", "formatted_body": f'<a href="https://matrix.to/#/{MAX}">max</a>'}, True),
            ("the bare name is not a mention", {"body": "hey max"}, False),
            ("@ of a longer name", {"body": "hey @maxine"}, False),
            ("a pill for someone else", {"body": "hey", "m.mentions": {"user_ids": [OTTO]}}, False),
            ("an empty message", {}, False),
        ):
            with self.subTest(name):
                self.assertEqual(WHO.mentions_self(content), expected)

    def test_names_self_is_a_whole_word_in_any_case(self):
        for text, expected in {
            "what do you think, max?": True,
            "MAX, are you there": True,
            "I like max's idea": True,
            "(max)": True,
            "maxine is late again": False,
            "set it to the maximum": False,
            "climax": False,
            "": False,
        }.items():
            with self.subTest(text):
                self.assertEqual(WHO.names_self(text), expected)

    def test_mentions_only_others(self):
        pill_for_otto = {"body": "x", "m.mentions": {"user_ids": [OTTO]}}
        self.assertTrue(WHO.mentions_only_others(pill_for_otto, "what is your status?"))
        self.assertFalse(WHO.mentions_only_others(pill_for_otto, "otto and max, go"))
        self.assertFalse(WHO.mentions_only_others({"body": "x", "m.mentions": {"user_ids": [OTTO, MAX]}}, "both of you"))
        self.assertFalse(WHO.mentions_only_others({"body": "x"}, "nobody is mentioned"))

    def test_opens_with_other(self):
        for text, expected in {
            "otto: what is your status?": "otto",
            "Otto 💕: what is your status?": "otto".capitalize(),
            "Alice, restart the server please": "Alice",
            "@otto what about you": "otto",
            "otto: what do you think of max?": "otto",
            "otto and Bob, can you check?": "otto",
            "maxine, are you coming?": "maxine",
            "otto and max, introduce yourselves": None,
            "max and otto, introduce yourselves": None,
            "otto & max: go": None,
            "what do you think about otto, max?": None,
            "ottoman empires are interesting": None,
            "": None,
        }.items():
            with self.subTest(text):
                self.assertEqual(WHO.opens_with_other(text), expected)


if __name__ == "__main__":
    unittest.main()
