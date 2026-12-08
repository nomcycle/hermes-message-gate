import json
import os
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer

from helpers import SETTINGS
from message_gate import judge

CHAT, DECISIONS = SETTINGS.judges


def chat_reply(content):
    return {"choices": [{"message": {"content": content}}]}


class FakePost:
    """Stands in for the HTTP request: records what was sent, answers from a list. An exception in the list is raised."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def __call__(self, asked, body):
        self.sent.append((asked, body))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def ask(post, judges=SETTINGS.judges, recent=("[alice] hi",), from_bot=False):
    panel = judge.Panel(judges, "max", SETTINGS.other_member_names, post)
    return str(panel.ask(recent, "[bob] max?", from_bot, True))


class PanelTest(unittest.TestCase):
    def test_first_judge_answers(self):
        post = FakePost(chat_reply('{"decision": "respond"}'))
        self.assertEqual(ask(post), "respond (chat-model)")
        (asked, body), = post.sent
        self.assertEqual(asked.model, "chat-model")
        self.assertEqual(body["provider"], {"zdr": True, "data_collection": "deny", "sort": "price"})
        self.assertEqual((body["temperature"], body["max_tokens"], body["response_format"]), (0, 200, {"type": "json_object"}))
        self.assertIn("otto, Alice, Bob, maxine", body["messages"][0]["content"])
        self.assertIn("[bob] max?", body["messages"][1]["content"])
        self.assertIn("from a human; direct reply to a message of max: yes", body["messages"][1]["content"])

    def test_the_judge_sees_the_earlier_messages_in_order_and_who_wrote_the_new_one(self):
        post = FakePost(chat_reply('{"decision": "hold"}'))
        ask(post, recent=("[alice] first (not shown to max)", "[bob] second (answered by max)"), from_bot=True)
        question = post.sent[0][1]["messages"][1]["content"]
        self.assertLess(question.index("[alice] first (not shown to max)"), question.index("[bob] second (answered by max)"))
        self.assertLess(question.index("[bob] second"), question.index("NEW MESSAGE (from the other AI agent"))
        post = FakePost(chat_reply('{"decision": "hold"}'))
        ask(post, recent=())
        self.assertIn("RECENT MESSAGES (oldest first):\n(none)", post.sent[0][1]["messages"][1]["content"])

    def test_a_failing_judge_falls_back_to_the_next(self):
        post = FakePost(TimeoutError(), {"answers": {"gate": {"type": "choice", "choice": "hold"}}})
        self.assertEqual(ask(post), "hold (decision-model)")
        self.assertEqual(sorted(post.sent[1][1]["questions"]["gate"]["criteria"]), ["hold", "respond"])

    def test_unclear_answers_fall_back_too(self):
        for unclear in ("I think respond", None, ""):
            with self.subTest(unclear):
                post = FakePost(chat_reply(unclear), {"answers": {"gate": {"choice": "respond"}}})
                self.assertEqual(ask(post), "respond (decision-model)")

    def test_json_in_a_code_fence_after_reasoning_is_understood(self):
        wrapped = '<think>maybe {"decision": "hold"}?</think>\n```json\n{"decision" : "respond"}\n```'
        self.assertEqual(ask(FakePost(chat_reply(wrapped))), "respond (chat-model)")

    def test_no_clear_answer_from_anyone_raises(self):
        with self.assertRaises(judge.NoVerdict):
            ask(FakePost(TimeoutError(), {"answers": {"gate": {"type": "refusal"}}}))
        with self.assertRaises(judge.NoVerdict):
            ask(FakePost(), judges=())

    def test_local_judge_gets_its_extra_fields_and_no_response_format(self):
        local = replace(CHAT, extra_body={"think": False}, json_mode=False)
        post = FakePost(chat_reply('{"decision": "hold"}'))
        self.assertEqual(ask(post, judges=(local,)), "hold (chat-model)")
        body = post.sent[0][1]
        self.assertTrue("provider" not in body and "response_format" not in body and body["think"] is False)


class HttpTest(unittest.TestCase):
    """The real request, against a server on this machine."""

    def setUp(self):
        seen = self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(chat_reply('{"decision": "hold"}')).encode())

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.local = replace(CHAT, url=f"http://127.0.0.1:{self.server.server_port}/v1/chat/completions")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_key_and_client_name_are_sent(self):
        os.environ["GATE_TEST_KEY"] = "test-key"
        self.assertEqual(ask(judge.post_json, judges=(replace(self.local, key_env="GATE_TEST_KEY"),)), "hold (chat-model)")
        headers, body = self.seen[0]
        self.assertEqual((headers["Authorization"], headers["User-Agent"]), ("Bearer test-key", judge.CLIENT_NAME))
        self.assertEqual(body["model"], "chat-model")

    def test_without_a_key_no_authorization_header(self):
        ask(judge.post_json, judges=(replace(self.local, key_env=""),))
        self.assertNotIn("Authorization", self.seen[0][0])

    def test_unreachable_server_is_a_failed_judge(self):
        with self.assertRaises(judge.NoVerdict):
            ask(judge.post_json, judges=(replace(CHAT, url="http://127.0.0.1:9/none", timeout_seconds=2),))


if __name__ == "__main__":
    unittest.main()
