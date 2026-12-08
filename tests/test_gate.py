"""The gate end to end, through the handler Hermes calls, with a stand-in judge."""
import asyncio
import os
import unittest
from dataclasses import replace

import message_gate
from helpers import ALICE, BOB, MAX, OTTO, ROOM, SECOND_ROOM, SETTINGS, event
from message_gate.gate import HELD_HEADER
from message_gate.judge import Verdict


class GateCase(unittest.TestCase):
    settings = SETTINGS

    def setUp(self):
        self.verdicts, self.asked = [], []
        self.hook = message_gate.build_hook(self.settings, self.judge)

    def judge(self, recent, line, sender_is_bot, is_reply_to_self):
        self.asked.append({"recent": recent, "line": line, "from_bot": sender_is_bot, "reply_to_self": is_reply_to_self})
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

    def passed(self, sender, text, **options):
        """Sends a message that mentions the agent, so it passes, and returns it to look at what the agent gets."""
        message = event(sender, f"{text} @max", **options)
        self.assertEqual(self.send(message), "pass")
        return message


class RulesTest(GateCase):
    def test_other_rooms_and_unlisted_senders_are_left_to_hermes(self):
        self.assertEqual(self.send(event(ALICE, "hi", room="!elsewhere:home.example")), "pass")
        stranger = event("@stranger:far.example", "hi")
        self.assertEqual(self.send(stranger), "pass")
        self.assertIsNone(stranger.channel_context)

    def test_rules_that_pass_without_the_judge(self):
        for name, message in {
            "@name": event(ALICE, "what now @max"),
            "mention pill": event(ALICE, "what now", mentions=[MAX]),
            "pill for the agent and for someone else": event(ALICE, "you two, go", mentions=[OTTO, MAX]),
            "a person's reply to the agent": event(BOB, "lol", reply_to=MAX),
            "command": event(ALICE, "/new"),
            "opens with both names": event(ALICE, "otto and max, introduce yourselves"),
            "a person names the agent": event(ALICE, "what do you think about that, max?"),
            "in capitals": event(BOB, "MAX can you check"),
            "named, with a pill for someone else": event(ALICE, "otto and max, go", mentions=[OTTO]),
            "another agent's mention": event(OTTO, "long report, then a question @max"),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.send(message), "pass")

    def test_rules_that_hold_without_the_judge(self):
        for name, message in {
            "pill for someone else": event(ALICE, "what is your status?", mentions=[OTTO]),
            "opens with another name": event(ALICE, "otto: what is your status?"),
            "with a comma": event(BOB, "Alice, restart the server please"),
            "with an @ and no punctuation": event(ALICE, "@otto what about you"),
            "opens with another name, agent named later": event(ALICE, "otto: what do you think of max?"),
            "opens with a name that begins like the agent's": event(BOB, "maxine, are you coming?"),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.send(message), "hold")

    def test_the_judge_decides_the_rest(self):
        self.assertEqual(self.send(event(ALICE, "that was funny"), "hold"), "hold")
        self.assertEqual(self.send(event(ALICE, "so what do you think?"), "respond"), "pass")
        self.assertEqual(self.send(event(BOB, "I think maxine is late again"), "hold"), "hold")   # not the agent's name
        self.assertEqual(self.send(event(OTTO, "talk later, max"), "hold"), "hold")               # another agent naming it
        self.assertEqual(self.send(event(ALICE, ""), "hold"), "hold")                             # a picture without text

    def test_without_a_judge_answer_the_message_is_held(self):
        self.assertEqual(self.send(event(ALICE, "hm"), "unreachable"), "hold")

    def test_the_judge_is_told_who_wrote_and_whether_it_replies_to_the_agent(self):
        self.send(event(OTTO, "I disagree with that", reply_to=MAX), "hold")   # another agent's reply is not a free pass
        self.send(event(ALICE, "interesting"), "hold")
        self.assertEqual([(a["line"], a["from_bot"], a["reply_to_self"]) for a in self.asked],
                         [("[otto] I disagree with that", True, True), ("[alice] interesting", False, False)])

    def test_every_decision_is_logged_with_its_reason(self):
        with self.assertLogs("hermes_plugins.message_gate", "INFO") as logs:
            self.send(event(ALICE, "otto: hello"))
        self.assertEqual(logs.output, [f"INFO:hermes_plugins.message_gate:message-gate: hold from {ALICE} (addressed to otto)"])


class BuildUpTest(GateCase):
    """Messages the agent did not see pile up; what does it get, and what does the judge get, when one passes?"""

    def test_a_conversation_builds_up_and_then_turns_to_the_agent(self):
        self.send(event(ALICE, "the build is red again"), "hold")
        self.send(event(BOB, "third time today"), "hold")
        self.send(event(ALICE, "it fails in the upload step"), "hold")
        turning_point = event(BOB, "can someone look at the logs?")
        self.assertEqual(self.send(turning_point, "respond"), "pass")
        # The judge decided with the build-up in front of it, oldest first, marked as not seen by the agent.
        self.assertEqual(self.asked[-1]["recent"], [
            "[alice] the build is red again (not shown to max)", "[bob] third time today (not shown to max)",
            "[alice] it fails in the upload step (not shown to max)"])
        # The agent gets the note, then the whole build-up in order, with the passing message itself.
        note, held = turning_point.channel_context.split(HELD_HEADER)
        self.assertTrue(note.startswith("[Note from the message gate"))
        self.assertIn("reply exactly [SILENT]", note)
        self.assertEqual(held.strip().splitlines(), ["[alice] the build is red again", "[bob] third time today",
                                                     "[alice] it fails in the upload step"])
        self.assertIs(turning_point.reply_expected, False)   # judged, not mentioned: the agent may stay silent

    def test_held_messages_are_handed_over_once(self):
        self.send(event(ALICE, "one"), "hold")
        self.assertIn("[alice] one", self.passed(BOB, "first").channel_context)
        second = self.passed(BOB, "second")
        self.assertNotIn(HELD_HEADER, second.channel_context)
        self.assertIn("because it mentions you. Answer it.", second.channel_context)
        self.assertIsNone(second.reply_expected)             # a mention expects an answer

    def test_after_an_answer_the_judge_sees_which_messages_the_agent_answered(self):
        self.send(event(ALICE, "that was funny"), "hold")
        self.passed(ALICE, "what is 12 times 12?")
        self.send(event(ALICE, "and 13 times 13?"), "respond")
        self.assertEqual(self.asked[-1]["recent"], ["[alice] that was funny (not shown to max)",
                                                    "[alice] what is 12 times 12? @max (answered by max)"])

    def test_the_judge_sees_the_last_eight_messages(self):
        for number in range(1, 11):
            self.send(event(ALICE, f"remark {number}"), "hold")
        self.send(event(ALICE, "remark 11"), "hold")
        self.assertEqual(self.asked[-1]["recent"], [f"[alice] remark {n} (not shown to max)" for n in range(3, 11)])

    def test_a_command_gets_no_note_but_still_the_held_messages(self):
        command = event(ALICE, "/new")
        self.send(command)
        self.assertIsNone(command.channel_context)
        self.send(event(ALICE, "one"), "hold")
        command = event(ALICE, "/status")
        self.send(command)
        self.assertTrue(command.channel_context.startswith(HELD_HEADER))

    def test_rooms_do_not_share_what_they_hold(self):
        self.send(event(ALICE, "only in the first room"), "hold")
        self.assertNotIn(HELD_HEADER, self.passed(ALICE, "hello", room=SECOND_ROOM).channel_context)
        self.assertIn("only in the first room", self.passed(ALICE, "hello").channel_context)

    def test_a_thread_has_its_own_list_and_the_room_learns_of_it_too(self):
        self.send(event(OTTO, "a side remark", thread="$thread"), "hold")
        in_thread = self.passed(ALICE, "go on", thread="$thread")
        self.assertIn("[otto] a side remark", in_thread.channel_context)
        self.assertNotIn("(in a thread)", in_thread.channel_context)
        self.assertIn("(in a thread) [otto] a side remark", self.passed(ALICE, "hello").channel_context)


class LimitsTest(GateCase):
    settings = replace(SETTINGS, held_max_messages=3, held_max_chars=40)

    def test_only_the_newest_held_messages_are_kept(self):
        for number in range(1, 6):
            self.send(event(ALICE, f"m{number}"), "hold")
        held = self.passed(BOB, "hello").channel_context.split(HELD_HEADER)[1].strip().splitlines()
        self.assertEqual(held, ["[alice] m3", "[alice] m4", "[alice] m5"])

    def test_long_held_text_is_cut_from_the_front(self):
        self.send(event(ALICE, "x" * 100 + " the end"), "hold")
        held = self.passed(BOB, "hello").channel_context.split(HELD_HEADER)[1].strip()
        self.assertEqual((len(held), held.endswith("the end")), (40, True))


class BotCapTest(GateCase):
    def fill_the_cap(self, room=ROOM):
        for number in (1, 2, 3):
            self.assertEqual(self.send(event(OTTO, f"question {number}?", room=room), "respond"), "pass")

    def test_after_three_in_a_row_bots_are_held_until_a_person_writes(self):
        self.fill_the_cap()
        self.assertEqual(self.send(event(OTTO, "question 4?")), "hold")
        self.assertEqual(self.send(event(OTTO, "hey @max")), "hold")                   # a mention does not beat the cap
        self.assertEqual(self.send(event(OTTO, "bye", thread="$thread")), "hold")      # nor does a thread of the room
        person = self.passed(BOB, "carry on")
        self.assertIn("[otto] question 4?", person.channel_context)
        self.assertIn("(in a thread) [otto] bye", person.channel_context)
        self.assertEqual(self.send(event(OTTO, "next?"), "respond"), "pass")

    def test_a_held_message_from_a_person_resets_the_count_too(self):
        self.fill_the_cap()
        self.send(event(ALICE, "you two are funny"), "hold")
        self.assertEqual(self.send(event(OTTO, "question 4?"), "respond"), "pass")

    def test_only_passed_bot_messages_count(self):
        for _ in range(5):
            self.assertEqual(self.send(event(OTTO, "hm"), "hold"), "hold")
        self.assertEqual(self.send(event(OTTO, "a real question?"), "respond"), "pass")

    def test_the_count_is_per_room(self):
        self.fill_the_cap()
        self.assertEqual(self.send(event(OTTO, "hello there?", room=SECOND_ROOM), "respond"), "pass")

    def test_the_note_names_the_other_agents_and_the_cap(self):
        note = self.passed(ALICE, "who is here").channel_context
        self.assertIn(f"Other AI agents in this room: {OTTO}.", note)
        self.assertIn("After 3 agent messages in a row", note)

    def test_room_bots_names_the_agents_of_this_room_only(self):
        self.hook = message_gate.build_hook(replace(SETTINGS, room_bots={ROOM: ("@only-here:home.example",)}), self.judge)
        self.assertIn("@only-here:home.example", self.passed(ALICE, "who is here").channel_context)
        self.assertNotIn(OTTO, self.passed(ALICE, "and here").channel_context)
        self.assertIn(OTTO, self.passed(ALICE, "who is here", room=SECOND_ROOM).channel_context)

    def test_without_other_agents_the_note_does_not_talk_about_them(self):
        self.hook = message_gate.build_hook(replace(SETTINGS, bots=()), self.judge)
        self.assertNotIn("Other AI agents", self.passed(ALICE, "hello").channel_context)


class FailureTest(GateCase):
    def test_when_the_gate_itself_fails_bots_are_dropped_and_people_pass(self):
        for sender, expected in ((OTTO, "hold"), (ALICE, "pass")):
            broken = event(sender, "x")
            broken.source = None
            with self.subTest(sender), self.assertLogs("hermes_plugins.message_gate", "ERROR"):
                self.assertEqual(self.send(broken), expected)

    def test_register_refuses_wrong_settings(self):
        os.environ["MESSAGE_GATE_CONFIG"] = "/nonexistent/gate.json"
        try:
            with self.assertRaises(message_gate.config.SettingsError):
                message_gate.register(ctx=None)
        finally:
            del os.environ["MESSAGE_GATE_CONFIG"]


del GateCase   # the base class has no tests of its own

if __name__ == "__main__":
    unittest.main()
