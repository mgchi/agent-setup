"""Behavioral checks for handing a long Conductor turn over before the turn cap ends it."""

import concurrent.futures
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import turn_handoff
from agent_context import HookInput, hook
from context_store import Project, Settings, Store
from team_runtime import Provider

NOTICE = "<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n</task-notification>"
TIMER = {"id": "a1", "type": "shell", "status": "running", "command": "sleep 60"}
CHAT = ("/Users/someone/Library/Application Support/com.conductor.app/agent-binaries/claude/2.1.341/claude "
        "--output-format stream-json --verbose --input-format stream-json --max-turns=1000 --model opus")


class HandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.settings_path = self.root / "settings.json"
        self.cwd = self.root / "project"
        self.cwd.mkdir()
        providers = [Provider(name=name, command=("unused",), model=name, effort="max") for name in ("claude", "codex")]
        self.store = Store(Settings(context_root=self.root / "context", providers=providers,
                                   projects=[Project(slug="example", roots=[self.cwd], advisers=False)]))
        for target in (patch.dict("os.environ", {"CONDUCTOR_WORKSPACE_ID": "workspace"}),
                       patch("turn_handoff.host_cap", return_value=12)):
            target.start()
            self.addCleanup(target.stop)

    def send(self, name: str, client: str = "claude", **values: object) -> str:
        event = HookInput.model_validate({"session_id": "session", "cwd": str(self.cwd), "hook_event_name": name,
                                          "prompt_id": "p1", **values})
        return hook(self.store, self.settings_path, event, client)

    def call(self, command: str = "echo hi", **values: object) -> str:
        return self.send("PreToolUse", tool_name="Bash", tool_input={"command": command}, **values)

    def refused(self, output: str) -> bool:
        if not output:
            return False
        decision = json.loads(output)["hookSpecificOutput"]
        self.assertEqual((decision["hookEventName"], decision["permissionDecision"]), ("PreToolUse", "deny"))
        return "Hand off now" in decision["permissionDecisionReason"]

    def spend(self, **values: object) -> None:
        """Make the six calls a cap of twelve allows, then one more that is refused."""
        for _ in range(6):
            self.assertEqual(self.call(**values), "")
        self.assertTrue(self.refused(self.call(**values)))

    def checkpoints(self) -> int:
        return len(list((self.store.local / "runs").glob("run-*/checkpoint.json")))

    def test_calls_pass_to_the_limit_and_then_only_the_timer_passes(self) -> None:
        for _ in range(3):
            self.assertEqual(self.call(agent_id="subagent"), "")
        self.spend()
        reason = json.loads(self.call())["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("`sleep 60`", reason)
        self.assertIn("run_in_background", reason)
        self.assertEqual(self.send("PreToolUse", tool_name="Bash", tool_input={"command": "sleep 60", "run_in_background": True}), "")
        for tool_input in ({"command": "sleep 60"}, {"command": "sleep 60; make deploy", "run_in_background": True}):
            self.assertTrue(self.refused(self.send("PreToolUse", tool_name="Bash", tool_input=tool_input)))
        self.assertTrue(self.refused(self.send("PreToolUse", tool_name="Read", tool_input={"file_path": str(self.cwd / "a.txt")})))
        self.assertEqual(self.call(agent_id="subagent"), "")

    def test_a_refusal_by_the_disclosure_guard_still_counts_and_keeps_its_reason(self) -> None:
        secret = "echo sk-" + "b" * 30
        for _ in range(7):
            self.assertIn("Local disclosure guard", self.call(secret))
        self.assertTrue(self.refused(self.call()))

    def test_other_clients_and_sessions_without_a_cap_are_never_refused(self) -> None:
        for _ in range(10):
            self.assertEqual(self.call(client="codex"), "")
        with patch("turn_handoff.host_cap", return_value=0):
            for _ in range(10):
                self.assertEqual(self.call(session_id="uncapped"), "")
        with patch.dict("os.environ", {"CONDUCTOR_WORKSPACE_ID": ""}), patch("turn_handoff.host_cap") as cap:
            for _ in range(10):
                self.assertEqual(self.call(session_id="terminal"), "")
            cap.assert_not_called()
        for _ in range(10):
            self.assertEqual(self.call(session_id="older-client", prompt_id=None, agent_id=None), "")

    def test_a_stop_with_a_live_timer_keeps_the_run_open_and_the_wake_up_continues_it(self) -> None:
        self.send("UserPromptSubmit", prompt="Run the long job.")
        self.spend()
        self.assertEqual(self.send("Stop", last_assistant_message="Handing off.", background_tasks=[TIMER]), "")
        self.assertEqual(self.checkpoints(), 0)
        woke = json.loads(self.send("UserPromptSubmit", prompt=NOTICE, prompt_id="p2"))["hookSpecificOutput"]
        self.assertEqual(woke["hookEventName"], "UserPromptSubmit")
        self.assertIn("hand-off", woke["additionalContext"])
        self.spend(prompt_id="p2")
        self.assertEqual(self.send("UserPromptSubmit", prompt=NOTICE, prompt_id="p3"), "")
        self.assertEqual(self.call(prompt_id="p3"), "")
        self.assertEqual(self.send("Stop", last_assistant_message="All done.", prompt_id="p3", background_tasks=[]), "")
        self.assertEqual(self.checkpoints(), 1)

    def test_a_stop_past_the_limit_with_no_timer_is_blocked_once(self) -> None:
        self.send("UserPromptSubmit", prompt="Run the long job.")
        self.spend()
        others = [{**TIMER, "status": "completed"}, {**TIMER, "command": "npm run dev"}, {**TIMER, "type": "agent"}]
        blocked = json.loads(self.send("Stop", last_assistant_message="Handing off.", background_tasks=others))
        self.assertEqual(blocked["decision"], "block")
        self.assertIn("`sleep 60`", blocked["reason"])
        self.assertEqual(self.checkpoints(), 0)
        self.assertEqual(self.send("Stop", last_assistant_message="All done.", background_tasks=[]), "")
        self.assertEqual(self.checkpoints(), 1)
        self.assertEqual(self.send("UserPromptSubmit", prompt=NOTICE, prompt_id="p2"), "")

    def test_a_stop_under_the_limit_is_left_to_the_usual_handling(self) -> None:
        self.send("UserPromptSubmit", prompt="Answer briefly.")
        self.assertEqual(self.call(), "")
        self.assertEqual(self.send("Stop", last_assistant_message="Answer.", background_tasks=[TIMER]), "")
        self.assertEqual(self.checkpoints(), 1)
        self.assertEqual(self.send("UserPromptSubmit", prompt=NOTICE, prompt_id="p2"), "")

    def test_a_notice_inside_the_waiting_turn_is_no_wake_up(self) -> None:
        self.spend()
        self.assertEqual(self.send("Stop", background_tasks=[TIMER]), "")
        self.assertEqual(self.send("UserPromptSubmit", prompt=NOTICE), "")
        self.assertIn("hand-off", self.send("UserPromptSubmit", prompt=NOTICE, prompt_id="p2"))

    def test_a_timer_that_ends_before_the_turn_does_is_asked_for_again(self) -> None:
        self.spend()
        self.assertEqual(self.send("Stop", background_tasks=[TIMER]), "")
        self.assertEqual(json.loads(self.send("Stop", background_tasks=[]))["decision"], "block")
        self.assertEqual(self.send("Stop", background_tasks=[TIMER]), "")
        self.assertIn("hand-off", self.send("UserPromptSubmit", prompt=NOTICE, prompt_id="p2"))

    def test_a_user_prompt_cancels_a_waiting_hand_off(self) -> None:
        self.spend()
        self.assertEqual(self.send("Stop", background_tasks=[TIMER]), "")
        self.assertNotIn("hand-off", self.send("UserPromptSubmit", prompt="Stop and report.", prompt_id="p2"))
        self.assertEqual(self.send("UserPromptSubmit", prompt=NOTICE, prompt_id="p3"), "")

    def test_hand_offs_end_after_the_limit_until_the_user_speaks(self) -> None:
        for leg in range(turn_handoff.MAX_HANDOFFS):
            self.spend(prompt_id=f"leg-{leg}")
            self.assertEqual(self.send("Stop", prompt_id=f"leg-{leg}", background_tasks=[TIMER]), "")
            self.assertIn("hand-off", self.send("UserPromptSubmit", prompt=NOTICE, prompt_id=f"leg-{leg + 1}"))
        for _ in range(10):
            self.assertEqual(self.call(prompt_id="last"), "")
        self.assertEqual(self.send("Stop", prompt_id="last", background_tasks=[]), "")
        self.send("UserPromptSubmit", prompt="Keep going.", prompt_id="next")
        self.spend(prompt_id="next")

    def test_parallel_calls_are_each_counted(self) -> None:
        allowed = turn_handoff.limit(40)
        with patch("turn_handoff.host_cap", return_value=40):
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                outputs = list(pool.map(lambda _: self.call(), range(allowed)))
            self.assertEqual(outputs, [""] * allowed)
            self.assertTrue(self.refused(self.call()))

    def test_a_broken_hand_off_store_or_process_listing_never_blocks_a_call(self) -> None:
        with patch("turn_handoff.host_cap", side_effect=subprocess.TimeoutExpired("ps", 2)):
            self.assertEqual(self.call(), "")
        with patch("turn_handoff.host_cap", side_effect=FileNotFoundError("ps")):
            self.assertEqual(self.call(), "")
        self.spend(prompt_id="p2")
        with self.store.connection() as connection:
            connection.execute("DROP TABLE handoff")
        self.assertEqual(self.call(prompt_id="p2"), "")
        self.assertEqual(self.send("UserPromptSubmit", prompt=NOTICE, prompt_id="p3"), "")
        self.send("UserPromptSubmit", prompt="Answer briefly.", prompt_id="p4")
        self.assertEqual(self.send("Stop", last_assistant_message="Answer.", prompt_id="p4", background_tasks=[]), "")
        self.assertEqual(self.checkpoints(), 1)

    def test_cleanup_forgets_old_hand_off_state(self) -> None:
        self.spend()
        with self.store.connection() as connection:
            connection.execute("UPDATE handoff SET updated=0")
        self.store.prune()
        self.assertEqual(self.call(), "")

    def test_the_limit_leaves_room_to_hand_off(self) -> None:
        self.assertEqual([turn_handoff.limit(cap) for cap in (1000, 100, 12, 11, 0)], [900, 90, 6, 0, 0])


class HostCapTests(unittest.TestCase):
    def cap(self, *commands: str) -> int:
        """Read the cap from a chain of ancestor commands, nearest first."""
        rows = {100 + depth: f"{101 + depth:>5} {command}\n" for depth, command in enumerate(commands)}

        def ps(arguments: list[str], **_: object) -> subprocess.CompletedProcess[str]:
            self.assertEqual(arguments[:5], ["ps", "-ww", "-o", "ppid=,command=", "-p"])
            return subprocess.CompletedProcess(arguments, 0, stdout=rows.get(int(arguments[5]), ""))

        with patch("turn_handoff.os.getppid", return_value=100), patch("turn_handoff.subprocess.run", side_effect=ps):
            return turn_handoff.host_cap()

    def test_it_reads_the_cap_of_the_chat_that_started_the_hook(self) -> None:
        hook_shell = "/bin/sh /Users/someone/.local/bin/agent-context hook --client claude"
        self.assertEqual(self.cap(hook_shell, CHAT, "conductor-runtime sidecar"), 1000)
        self.assertEqual(self.cap(hook_shell, "/opt/bin/hsclaude --input-format=stream-json --max-turns 50"), 50)

    def test_a_nested_or_one_shot_run_has_no_cap_to_hand_off_from(self) -> None:
        shell = "/bin/zsh -c agent-context hook --client claude"
        self.assertEqual(self.cap(shell, "claude -p hello", "/bin/zsh -c claude -p hello", CHAT), 0)
        self.assertEqual(self.cap(shell, "node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js -p hello", CHAT), 0)
        self.assertEqual(self.cap(shell, "/usr/local/bin/claude -p --max-turns 5 hello", CHAT), 0)
        self.assertEqual(self.cap(shell, "/bin/zsh -l", "login -fp someone"), 0)


if __name__ == "__main__":
    unittest.main()
