"""The gate end to end, through the handler Hermes calls, with a stand-in judge."""
import asyncio
import unittest
from dataclasses import replace

import message_gate
from helpers import BOT, ROOM, SEAN, SETTINGS, VAUGHN, event
from message_gate.gate import HELD_HEADER
from message_gate.judge import Verdict


class GateTest(unittest.TestCase):
    def setUp(self):
        self.verdicts = []
        self.hook = message_gate.build_hook(SETTINGS, self.judge)

    def judge(self, recent, line, sender_is_bot, is_reply_to_self):
        verdict = self.verdicts.pop(0)   # an empty list means the judge was asked although a rule should have decided
        if verdict == "unreachable":
            raise TimeoutError()
        return Verdict(verdict == "respond", "stub")

    def send(self, message, judge_says=None):
        """Returns "pass" or "hold". With judge_says the judge must be asked; without it, it must not be."""
        if judge_says:
            self.verdicts.append(judge_says)
        result = asyncio.run(self.hook(event=message, gateway=None, session_store=None))
        self.assertEqual(self.verdicts, [], "the judge was expected to be asked")
        return "hold" if result else "pass"

    def test_other_rooms_and_unlisted_senders_are_left_to_hermes(self):
        self.assertEqual(self.send(event(SEAN, "hi", room="!other:x")), "pass")
        self.assertEqual(self.send(event("@stranger:x", "hi")), "pass")

    def test_rules_that_pass_without_the_judge(self):
        for name, message in {
            "mention": event(SEAN, "what now", mention=True),
            "reply to the agent": event(VAUGHN, "lol", reply_to=SETTINGS.self_id),
            "command": event(SEAN, "/new"),
            "opens with both names": event(SEAN, "test1 and pup, introduce yourselves"),
            "a person names the agent": event(SEAN, "What do you think about test1 pup?"),
            "named, with a mention of someone else": event(SEAN, "test1 and pup, go", mention_other=BOT),
            "a bot's mention": event(BOT, "long essay, then a question", mention=True),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.send(message), "pass")

    def test_rules_that_hold_without_the_judge(self):
        for name, message in {
            "mentions someone else": event(SEAN, "test1: what is your purpose?", mention_other=BOT),
            "opens with another name": event(SEAN, "test1 💕: What is your purpose?"),
            "same with a comma": event(VAUGHN, "B2EMO, restart the server please"),
            "opens with another name, agent named later": event(SEAN, "test1: what do you think of pup?"),
            "another name without punctuation": event(SEAN, "@test1 what about you"),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.send(message), "hold")

    def test_the_judge_decides_the_rest(self):
        self.assertEqual(self.send(event(SEAN, "LMAO"), "hold"), "hold")
        self.assertEqual(self.send(event(SEAN, "so what do you think?"), "respond"), "pass")
        self.assertEqual(self.send(event(VAUGHN, "so puppy is late again"), "hold"), "hold")   # "puppy" is not "pup"
        self.assertEqual(self.send(event(BOT, "talk later, pup"), "hold"), "hold")              # a bot naming it is judged
        self.assertEqual(self.send(event(SEAN, "hm"), "unreachable"), "hold")

    def test_held_messages_arrive_with_the_next_pass_then_the_list_is_empty(self):
        self.send(event(SEAN, "LMAO"), "hold")
        self.send(event(VAUGHN, "craftsmanship 10/10"), "hold")
        passed = event(SEAN, "so what do you think?")
        self.send(passed, "respond")
        context = passed.channel_context
        self.assertTrue(context.startswith("[Note from the message gate"))
        self.assertIn("reply exactly [SILENT]", context.split(HELD_HEADER)[0])
        self.assertIn(BOT, context)
        self.assertIn(HELD_HEADER, context)
        self.assertIn("LMAO", context)
        self.assertIn("10/10", context)
        self.assertIs(passed.reply_expected, False)
        again = event(SEAN, "again", mention=True)
        self.send(again)
        self.assertNotIn(HELD_HEADER, again.channel_context)
        self.assertIn("because it mentions you. Answer it.", again.channel_context)
        self.assertIsNone(again.reply_expected)

    def test_a_command_gets_no_note(self):
        command = event(SEAN, "/new")
        self.send(command)
        self.assertIsNone(command.channel_context)

    def test_room_bots_names_the_agents_of_this_room_only(self):
        self.hook = message_gate.build_hook(replace(SETTINGS, room_bots={ROOM: ("@only-this-one:x",)}), self.judge)
        message = event(SEAN, "who is here", mention=True)
        self.send(message)
        self.assertIn("@only-this-one:x", message.channel_context)
        self.assertNotIn(BOT, message.channel_context)

    def test_bots_are_capped_until_a_person_writes(self):
        for number in (1, 2, 3):
            self.assertEqual(self.send(event(BOT, f"question {number}?"), "respond"), "pass")
        self.assertEqual(self.send(event(BOT, "question 4?")), "hold")
        self.assertEqual(self.send(event(BOT, "hey", mention=True)), "hold")      # a mention does not beat the cap
        self.assertEqual(self.send(event(BOT, "bye", thread="$t1")), "hold")      # nor does a thread of the room
        person = event(VAUGHN, "carry on", mention=True)
        self.assertEqual(self.send(person), "pass")
        self.assertIn("question 4?", person.channel_context)
        self.assertIn("(in a thread) [@b2emo] bye", person.channel_context)
        self.assertEqual(self.send(event(BOT, "next?"), "respond"), "pass")

    def test_a_pass_in_a_thread_hands_over_that_threads_held_messages(self):
        self.send(event(BOT, "pup is a printer", thread="$t2"), "hold")
        passed = event(SEAN, "go on", thread="$t2", mention=True)
        self.send(passed)
        self.assertIn("pup is a printer", passed.channel_context)
        self.assertNotIn("(in a thread)", passed.channel_context)

    def test_when_the_gate_itself_fails_bots_are_dropped_and_people_pass(self):
        for sender, expected in ((BOT, "hold"), (SEAN, "pass")):
            broken = event(sender, "x")
            broken.source = None
            with self.subTest(sender), self.assertLogs("hermes_plugins.message_gate", "ERROR"):
                self.assertEqual(self.send(broken), expected)

    def test_every_decision_is_logged_with_its_reason(self):
        with self.assertLogs("hermes_plugins.message_gate", "INFO") as logs:
            self.send(event(SEAN, "test1: hello"))
        self.assertEqual(logs.output, [f"INFO:hermes_plugins.message_gate:message-gate: hold from {SEAN} (addressed to test1)"])


class RegisterTest(unittest.TestCase):
    def test_register_refuses_wrong_settings(self):
        import os
        os.environ["MESSAGE_GATE_CONFIG"] = "/nonexistent/gate.json"
        try:
            with self.assertRaises(message_gate.config.SettingsError):
                message_gate.register(ctx=None)
        finally:
            del os.environ["MESSAGE_GATE_CONFIG"]


if __name__ == "__main__":
    unittest.main()
