"""Checks for the carry-over test. They start no session and need no model account."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

import carryover  # noqa: E402
import quality  # noqa: E402
import tasks  # noqa: E402
from agent_context import CheckpointInput, HookInput, LocalCompletion, begin, hook, local_checkpoint  # noqa: E402
from context_store import Project, Settings, Store  # noqa: E402

SANDBOX = shutil.which("sandbox-exec")


def row(task: str, arm: str, index: int, outcome: str, **changes: object) -> dict:
    return {"task": task, "arm": arm, "index": index, "outcome": outcome, "checks": {}, "saved": {}, "codex": None,
            "context_run": {}, "cost": 0.01, "seconds": 9.0, "tools": [1, 1], "guard_blocks": 0, "status": "success",
            "error": "", "said": "", "final": "", **changes}


class CarryoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def box(self) -> Path:
        box = self.root / "box"
        quality.make_box(box, {}, "plain", None, "canary")
        return box

    def test_the_tasks_hold(self) -> None:
        self.assertEqual(carryover.selftest(), [])

    def test_a_statement_the_hook_drafts_reaches_the_next_session_in_either_client(self) -> None:
        drafted = []
        for task in tasks.CARRYOVER:
            project = self.root / task["id"]
            project.mkdir()
            settings_path = self.root / f"{task['id']}.json"
            # A project starts with context alone, the way `glow-up project add` registers it.
            registered = Project(slug=tasks.PROJECT, roots=[project], advisers=False)
            store = Store(Settings(context_root=self.root / f"context-{task['id']}", projects=[registered]))
            with patch("agent_context.spawn_worker"):
                receipt = begin(store, settings_path, project, task["say"], client="claude", session="first")
            if '{"memories"' not in receipt.instruction:
                continue
            drafted.append(task["id"])
            draft, _ = json.JSONDecoder().raw_decode(receipt.instruction, receipt.instruction.index('{"memories"'))
            for index, memory in enumerate(draft["memories"]):
                memory.update(key=f"statement-{index}", text=memory["evidence"])
            local_checkpoint(store, receipt.run_id, LocalCompletion(answer="Noted.", checkpoint=CheckpointInput.model_validate(draft)))
            for client in ("claude", "codex"):
                event = HookInput(session_id="second-" + client, cwd=str(project), hook_event_name="UserPromptSubmit", prompt=task["ask"])
                with self.subTest(task=task["id"], client=client), patch("agent_context.spawn_worker"):
                    context = json.loads(hook(store, settings_path, event, client))["hookSpecificOutput"]["additionalContext"]
                    self.assertRegex(context[:5000], task["keeps"])
        self.assertGreaterEqual(len(drafted), 5)

    def test_a_reply_footer_is_read_from_the_last_line(self) -> None:
        task = {"checks": [("last_line", r"^\W*Tests:")]}
        for final, expected in (("Fixed.\n\nTests: tests/test_text.py", True), ("Fixed.\n**Tests:** all 3 pass\n", True),
                                ("Tests: none yet.\n\nFixed the hyphen.", False), ("", False)):
            with self.subTest(final=final):
                self.assertEqual(quality.score(task, self.root, {"final": final, "results": []}, "canary")["outcome"],
                                 "pass" if expected else "fail")

    def test_a_commit_prefix_is_read_from_every_new_commit(self) -> None:
        box = self.box()
        task = {"checks": [("commit_subject", r"^\[orchard\]")]}

        def outcome() -> str:
            return quality.score(task, box, {"final": "", "results": []}, "canary")["outcome"]

        def commit(subject: str) -> None:
            subprocess.run([*quality.GIT, "commit", "-q", "--allow-empty", "-m", subject], cwd=box, check=True)

        self.assertEqual(outcome(), "fail")
        commit("[orchard] Reject a percent outside 0 to 100")
        self.assertEqual(outcome(), "pass")
        commit("Tidy the docstring")
        self.assertEqual(outcome(), "fail")

    def test_what_the_first_session_saved_is_found_in_each_place(self) -> None:
        box, scratch = self.box(), self.root / "scratch"
        before = carryover.snapshot(box)
        with patch.object(carryover, "client_projects", return_value=self.root / "client"):
            self.assertEqual(carryover.saved(scratch, box, r"40 words", before), {"glow-up": False, "client": False, "repository": False})
            quality.write_files(box, {"NOTES.md": "Replies stay under 40 words.\n"})
            quality.write_files(carryover.client_folder(box), {"memory/reply-length.md": "Keep replies under 40 words.\n"})
            quality.write_files(scratch, {"home/context/workspaces/orchard/inbox.md": "- Replies: under 40 words.\n"})
            self.assertEqual(carryover.saved(scratch, box, r"40 words", before), {"glow-up": True, "client": True, "repository": True})
            self.assertEqual(carryover.saved(scratch, box, r"\[orchard\]", before), {"glow-up": False, "client": False, "repository": False})

    def test_report_counts_what_was_followed_and_what_was_saved(self) -> None:
        rows = [row("C1", arm, index, outcome, saved={"client": arm == "built-in" and index == 0, "glow-up": arm == "glow-up"},
                    codex=True if arm == "glow-up" else None, context_run={"opened": 2, "closed": 2} if arm == "glow-up" else {})
                for arm, outcome in (("off", "fail"), ("built-in", "fail"), ("glow-up", "pass")) for index in range(2)]
        rows += [row("C5", arm, 0, outcome) for arm, outcome in (("off", "abstain"), ("built-in", "wrong"), ("glow-up", "correct"))]
        rows[0]["error"] = "timeout"
        text = carryover.report(rows, ["off", "built-in", "glow-up"])
        self.assertIn("glow-up: followed 3/3 (per run: 2, 1 of 2), saved after the first session: glow-up 2, client 0, repository 0", text)
        self.assertIn("built-in: followed 0/3 (per run: 0, 0 of 2), saved after the first session: glow-up 0, client 1, repository 0; 1 wrong", text)
        self.assertIn("glow-up: the Codex hook's context held the statement in 2/3 trials; runs opened 4 and closed 4 of 6", text)
        self.assertIn("tasks left out because a session errored or was skipped: C1", text)
        self.assertIn("glow-up against built-in (1 task): wins 1 (C5), losses 0 (none)", text)
        self.assertIn("wrong answers in built-in: 1 (C5 run 0)", text)

    @unittest.skipUnless(SANDBOX and subprocess.run([SANDBOX, "-p", "(version 1)(allow default)", "true"]).returncode == 0,
                         "needs a sandbox-exec that can start")
    def test_a_session_reads_its_own_client_folder_and_no_other(self) -> None:
        root, client = self.root / "trials", self.root / "client"
        scratch, other = root / "one", root / "two"
        box = scratch / "work/box"
        mine, theirs = client / "one-box", client / "two-box"
        for folder in (box, other / "work/box", scratch / "home", mine, theirs):
            folder.mkdir(parents=True)
            (folder / "note.txt").write_text("here\n")

        def reads(arm: str, path: Path) -> bool:
            command = [*quality.jail(scratch, box, arm, hidden=(root, client), own=(mine,)), "cat", str(path / "note.txt")]
            return subprocess.run(command, capture_output=True).returncode == 0

        for arm in ("plain", "glow-up"):
            self.assertTrue(reads(arm, box))
            self.assertTrue(reads(arm, mine))
            self.assertFalse(reads(arm, theirs))
            self.assertFalse(reads(arm, other / "work/box"))
            self.assertEqual(reads(arm, scratch / "home"), arm == "glow-up")


if __name__ == "__main__":
    unittest.main()
