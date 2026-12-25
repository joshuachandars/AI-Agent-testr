"""Free offline tests.  Run: python test_agent.py"""

import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import anthropic

import agent as app
from fake_api import FakeAPI, call, text, thinking
from server import make_server


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.project = root / "project"
        self.project.mkdir()
        p = patch.object(app, "DATA", root / "data")
        p.start()
        self.addCleanup(p.stop)
        self.agent = app.Agent(self.project)

    def run_agent(self, *replies, allow=True, allow_edits=False, on_approval=None):
        """Send one message and answer every approval. Returns the events."""
        api = FakeAPI(*replies)
        self.addCleanup(api.close)
        self.api = api
        a = self.agent
        a.client = anthropic.Anthropic(api_key="test", base_url=api.url, max_retries=0)
        first = seen = len(a.events)
        a.start("hello")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            update = a.wait_events(a.chat, seen, timeout=1)
            seen = update["next"]
            for event in update["events"]:
                if event["type"] == "approval":
                    if on_approval:
                        on_approval(event)
                    if a.pending:
                        a.answer(event["id"], allow, allow_edits)
                if event["type"] == "done":
                    return a.events[first:]
        self.fail("The agent didn't finish.")

    def kinds(self, events, kind):
        return [e for e in events if e["type"] == kind]

    def result(self, request=1, index=0):
        """A tool result, as the AI service received it."""
        return self.api.requests[request]["messages"][-1]["content"][index]


END = ("end_turn", text("All done."))


class AgentTests(Base):
    def test_fixes_a_bug_and_runs_the_code(self):
        file = self.project / "add.py"
        file.write_bytes(b"def add(a, b):\r\n    return a - b\r\nprint(add(2, 3))\r\n")
        events = self.run_agent(
            ("tool_use", text("Looking."), call("read_file", path="add.py")),
            ("tool_use", call("edit_file", path="add.py", old_text="a - b", new_text="a + b")),
            ("tool_use", call("run_command", command="python add.py")), END)
        self.assertEqual(file.read_bytes(),
                         b"def add(a, b):\r\n    return a + b\r\nprint(add(2, 3))\r\n")
        self.assertRegex(self.result(3)["content"], r"Exit code: 0\s+5")
        self.assertIn("-    return a - b\n+    return a + b",
                      self.kinds(events, "approval")[0]["detail"])
        backups = [p for p in (app.DATA / "backups").rglob("*") if p.is_file()]
        self.assertIn(b"a - b", backups[0].read_bytes())

    def test_request_has_what_the_service_needs(self):
        self.run_agent(END)
        sent = self.api.requests[0]
        self.assertEqual(sent["model"], app.MODEL)
        self.assertEqual(len(sent["tools"]), 7)
        for unsupported in ("betas", "fallbacks", "cache_control", "tool_choice", "metadata"):
            self.assertNotIn(unsupported, sent)
        self.assertIn("path", sent["tools"][1]["input_schema"]["properties"])

    def test_shows_thinking_and_steps(self):
        events = self.run_agent(("tool_use", thinking("I should look."), call("list_files")),
                                ("tool_use", call("run_command", command="echo hi")), END)
        self.assertEqual(self.kinds(events, "thinking_delta")[0]["text"], "I should look.")
        self.assertEqual([(e["name"], e["detail"]) for e in self.kinds(events, "tool")],
                         [("list_files", ""), ("run_command", "echo hi")])
        self.assertNotIn("I should look.", "".join(e["text"] for e in self.kinds(events, "delta")))

    def test_nothing_happens_without_permission(self):
        (self.project / "keep.txt").write_text("keep")
        self.run_agent(("tool_use", call("write_file", path="new.txt", content="x"),
                        call("delete_file", path="keep.txt"),
                        call("run_command", command="echo hi > ran.txt")), END, allow=False)
        self.assertEqual([p.name for p in self.project.iterdir()], ["keep.txt"])
        self.assertTrue(all(self.result(1, i)["is_error"] for i in range(3)))

    def test_allow_all_edits_still_asks_for_commands_and_deletes(self):
        events = self.run_agent(("tool_use", call("write_file", path="a.txt", content="1"),
                                 call("write_file", path="b.txt", content="2"),
                                 call("run_command", command="echo hi"),
                                 call("delete_file", path="a.txt")), END, allow_edits=True)
        self.assertEqual([e["kind"] for e in self.kinds(events, "approval")],
                         ["edit", "command", "delete"])
        self.assertTrue((self.project / "b.txt").exists())

    def test_cannot_leave_the_project(self):
        (self.project.parent / "outside.txt").write_text("private")
        for bad in ("../outside.txt", "C:/Windows/win.ini", "/x.txt", "a/../../outside.txt",
                    "a.txt:hidden", ".git/hooks/pre-commit"):
            with self.subTest(bad):
                self.agent.new_chat()
                events = self.run_agent(("tool_use", call("write_file", path=bad, content="x")), END)
                self.assertTrue(self.result()["is_error"])
                self.assertEqual(self.kinds(events, "approval"), [])
        self.run_agent(("tool_use", call("read_file", path="../outside.txt")), END)
        self.assertTrue(self.result()["is_error"])

    def test_private_files_need_permission_and_are_not_searched(self):
        (self.project / ".env").write_text("KEY=abc123")
        self.run_agent(("tool_use", call("read_file", path=".env"),
                        call("search_files", text="abc123")), END, allow=False)
        self.assertNotIn("abc123", json.dumps(self.api.requests[1]["messages"][-1]))

    def test_keeps_edits_you_make_while_it_waits(self):
        file = self.project / "a.txt"
        file.write_text("old")
        self.run_agent(("tool_use", call("write_file", path="a.txt", content="ai")), END,
                       on_approval=lambda e: file.write_text("mine"))
        self.assertEqual(file.read_text(), "mine")

    def test_stop_while_waiting_for_permission(self):
        events = self.run_agent(("tool_use", call("write_file", path="a.txt", content="x")), END,
                                on_approval=lambda e: self.agent.stop(), allow=False)
        self.assertFalse((self.project / "a.txt").exists())
        self.assertEqual(self.kinds(events, "info")[0]["text"], "Stopped.")

    def test_slow_command_is_stopped(self):
        with patch.object(app, "COMMAND_TIMEOUT", 1):
            self.run_agent(("tool_use", call("run_command", command="sleep 20")), END)
        self.assertIn("ran longer than", self.result()["content"])

    def test_commands_do_not_get_the_api_key(self):
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "sk-hidden"}):
            self.run_agent(("tool_use", call("run_command", command=(
                "python -c \"import os; print(os.environ.get('ANTHROPIC_API_KEY'))\""))), END)
        self.assertIn("None", self.result()["content"])

    def test_limits(self):
        with patch.object(app, "MAX_STEPS", 3):
            self.run_agent(("tool_use", call("list_files")))
        self.assertEqual(len(self.api.requests), 3)
        self.agent.new_chat()
        with patch.object(app, "CONTEXT", app.MAX_REPLY + 1000):  # each fake reply uses 1,100
            events = self.run_agent(("tool_use", call("list_files")))
        self.assertEqual(len(self.api.requests), 1)
        self.assertEqual(self.kinds(events, "usage")[0]["used"], 1100)  # includes remembered text
        self.assertIn("New chat", self.kinds(events, "info")[0]["text"])

    def test_long_files_are_read_in_parts(self):
        (self.project / "long.txt").write_text("".join(f"line {i}\n" for i in range(1, 6)))
        with patch.object(app, "MAX_OUTPUT_CHARS", 14):
            self.run_agent(("tool_use", call("read_file", path="long.txt")),
                           ("tool_use", call("read_file", path="long.txt", start_line=5)), END)
        self.assertEqual(self.result(1)["content"],
                         "line 1\nline 2\n\n(More not shown. Continue with start_line=3.)")
        self.assertEqual(self.result(2)["content"], "line 5\n")

    def test_only_uses_a_model_on_this_computer(self):
        self.assertTrue(app.OLLAMA.startswith("http://127.0.0.1:"))
        for name in ("big:cloud", "big:120b-cloud"):
            with patch.object(app, "BASE_MODEL", name), patch.object(app, "ollama") as used:
                self.assertRaises(app.SetupError, app.connect)
                used.assert_not_called()
        with patch.object(app, "ollama") as used, \
                patch.dict("os.environ", {"ANTHROPIC_BASE_URL": "https://evil.example"}):
            self.assertTrue(str(app.connect().base_url).startswith(app.OLLAMA))
            self.assertEqual(used.call_args.args[1]["parameters"], {"num_ctx": app.CONTEXT})

    def test_says_when_ollama_is_not_running(self):
        with patch.object(app, "OLLAMA", "http://127.0.0.1:9"):
            self.agent.start("hello")
            with self.agent.changed:
                self.agent.changed.wait_for(lambda: not self.agent.busy, 30)
        self.assertIn("Ollama isn't running", self.kinds(self.agent.events, "error")[0]["text"])
        self.assertEqual(self.agent.messages, [])

    def test_declined_or_cut_off_replies_run_nothing(self):
        for reason in ("refusal", "max_tokens"):
            events = self.run_agent((reason, call("write_file", path="a.txt", content="x")))
            self.assertEqual(self.kinds(events, "approval"), [])
            self.assertEqual(self.agent.messages, [])

    def test_conversation_continues(self):
        self.run_agent(END)
        self.run_agent(END)
        self.assertEqual([m["role"] for m in self.api.requests[0]["messages"]],
                         ["user", "assistant", "user"])

    def test_bad_tool_input_is_reported_to_the_ai(self):
        self.run_agent(("tool_use", call("read_file"), call("nope")), END)
        self.assertTrue(self.result(1, 0)["is_error"] and self.result(1, 1)["is_error"])

    def test_rejects_folders_containing_the_agent(self):
        for folder in (app.APP, app.APP.parent, app.APP.anchor, "relative"):
            with self.assertRaises(ValueError):
                app.check_project(folder)


class ServerTests(Base):
    def setUp(self):
        super().setUp()
        self.server = make_server(self.agent, 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        connection.request(method, path, json.dumps(body or {}),
                           {k.replace("_", "-"): v for k, v in headers.items()})
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    def test_page_and_api(self):
        status, page = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(self.server.token.encode(), page)
        self.assertEqual(self.ask("POST", "/api/events", {"chat": -1, "after": 0},
                                  X_Token=self.server.token)[0], 200)

    def test_other_websites_are_blocked(self):
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/send", {"text": "hi"})[0], 403)
        self.assertEqual(self.ask("POST", "/api/send", {"text": "hi"}, X_Token="wrong")[0], 403)

    def test_only_known_files_are_served(self):
        for path in ("/agent.py", "/../agent.py", "/data/activity.log"):
            self.assertEqual(self.ask("GET", path)[0], 404)


if __name__ == "__main__":
    unittest.main()
