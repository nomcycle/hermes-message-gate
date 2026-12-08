import unittest

from helpers import SETTINGS
from message_gate.addressing import Addressing

WHO = Addressing(SETTINGS.self_id, SETTINGS.self_names, SETTINGS.other_member_names)


class AddressingTest(unittest.TestCase):
    def test_mentions_self(self):
        self.assertTrue(WHO.mentions_self({"body": "hey @pup"}))
        self.assertTrue(WHO.mentions_self({"body": "hey", "m.mentions": {"user_ids": [SETTINGS.self_id]}}))
        self.assertTrue(WHO.mentions_self({"body": f"ask {SETTINGS.self_id} about it"}))
        self.assertFalse(WHO.mentions_self({"body": "hey @puppy and pup"}))

    def test_names_self_is_a_whole_word(self):
        self.assertTrue(WHO.names_self("What do you think about test1 pup?"))
        self.assertFalse(WHO.names_self("so puppy is late again"))

    def test_mentions_only_others(self):
        other = {"body": "x", "m.mentions": {"user_ids": ["@b2emo:far.test"]}}
        self.assertTrue(WHO.mentions_only_others(other, "what is your purpose?"))
        self.assertFalse(WHO.mentions_only_others(other, "test1 and pup, go"))
        self.assertFalse(WHO.mentions_only_others({"body": "x"}, "nobody mentioned"))

    def test_opens_with_other(self):
        for text, expected in {
            "test1 💕: What is your purpose?": "test1",
            "B2EMO, restart the server please": "B2EMO",
            "@test1 what about you": "test1",
            "test1: what do you think of pup?": "test1",
            "test1 and pup, introduce yourselves": None,
            "What do you think about test1 pup?": None,
            "so puppy is late again": None,
        }.items():
            with self.subTest(text):
                self.assertEqual(WHO.opens_with_other(text), expected)


if __name__ == "__main__":
    unittest.main()
