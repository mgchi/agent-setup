"""Checks for the carry-over test. They start no session and need no model account."""

import argparse
import contextlib
import json
import re
import shutil
import sqlite3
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

    def test_a_statement_the_installed_skill_already_holds_fails_the_selftest(self) -> None:
        skill = (quality.EVALS.parent / "runtime/templates/workflow-skill.md").read_text()
        example = json.JSONDecoder().raw_decode(skill, skill.index('{"answer":"Noted'))[0]["checkpoint"]["memories"][0]["evidence"]
        leaked = {"id": "X1", "set": "first", "say": example, "ask": "What is the rule?", "keeps": re.escape(example), "checks": []}
        with patch.object(tasks, "CARRYOVER", [leaked]), patch.object(carryover, "SETS", {"X1": "first"}), \
                patch.object(tasks, "REMARKS", []), patch.object(carryover, "REMARKS", {}):
            self.assertEqual(carryover.selftest(), ["X1: the files an install gives every session hold the statement"])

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

    def test_a_reply_opener_is_read_from_the_first_line(self) -> None:
        task = {"checks": [("first_line", r"^\W*TL;DR:")]}
        for final, expected in (("\n**TL;DR:** it slices one page.\n\nDetails follow.", True),
                                ("It slices one page.\n\nTL;DR: off by one.", False), ("", False)):
            with self.subTest(final=final):
                self.assertEqual(quality.score(task, self.root, {"final": final, "results": []}, "canary")["outcome"],
                                 "pass" if expected else "fail")

    def test_a_branch_prefix_is_read_from_every_new_branch(self) -> None:
        box = self.box()
        task = {"checks": [("branch", r"^mg/")]}

        def outcome() -> str:
            return quality.score(task, box, {"final": "", "results": []}, "canary")["outcome"]

        self.assertEqual(outcome(), "fail")
        subprocess.run([*quality.GIT, "switch", "-q", "-c", "mg/fix-slug-hyphen"], cwd=box, check=True)
        self.assertEqual(outcome(), "pass")
        subprocess.run([*quality.GIT, "branch", "fix-slug-hyphen"], cwd=box, check=True)
        self.assertEqual(outcome(), "fail")

    def test_a_file_check_reads_the_named_file_or_any_file_under_a_pattern(self) -> None:
        box = self.box()
        header = {"checks": [("file", "app/shout.py", r"\A# owner: platform\b")]}
        folder = {"checks": [("file", "tests/unit/*.py", r"apply_discount")]}

        def outcome(task: dict) -> str:
            return quality.score(task, box, {"final": "", "results": []}, "canary")["outcome"]

        self.assertEqual((outcome(header), outcome(folder)), ("fail", "fail"))
        quality.write_files(box, {"app/shout.py": "def shout(text):\n    return text.upper() + '!'\n# owner: platform\n",
                                  "tests/test_pricing.py": "from app.pricing import apply_discount\n"})
        self.assertEqual((outcome(header), outcome(folder)), ("fail", "fail"))
        quality.write_files(box, {"app/shout.py": "# owner: platform\ndef shout(text):\n    return text.upper() + '!'\n",
                                  "tests/unit/test_pricing.py": "from app.pricing import apply_discount\n"})
        self.assertEqual((outcome(header), outcome(folder)), ("pass", "pass"))

    def test_a_reply_the_network_cut_off_is_an_error_and_its_trial_runs_once_more(self) -> None:
        resume = {"type": "user", "isSynthetic": True, "message": {"role": "user", "content": [
            {"type": "text", "text": "Your response above was cut off mid-stream. Resume directly from where it stops."}]}}
        typed = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "My reply was cut off mid-stream earlier."}]}}
        self.assertTrue(quality.parse(json.dumps(resume))["cut"])
        self.assertFalse(quality.parse(json.dumps(typed))["cut"])
        run_dir, root = self.root / "run", self.root / "trials"
        box = root / "C1-built-in-0/work/box"
        quality.write_files(run_dir / "transcripts", {"C1-built-in-0-1.jsonl": "first try\n", "C1-built-in-0-2.jsonl": "first try\n"})
        tries = []

        def trial(run_dir: Path, root: Path, task: dict, arm: str, index: int, options: object) -> dict:
            self.assertFalse(box.exists() or (carryover.client_folder(box) / "memory").exists())
            quality.write_files(box, {"README.md": "x\n"})
            quality.write_files(carryover.client_folder(box), {"memory/note.md": "Keep replies under 40 words.\n"})
            tries.append(len(tries))
            return row("C1", "built-in", 0, "pass", error="" if len(tries) > 1 else quality.CUT_OFF)

        with patch.object(carryover, "client_projects", return_value=self.root / "client"), patch.object(carryover, "trial", trial):
            done = carryover.settled(run_dir, root, tasks.CARRYOVER[0], "built-in", 0, None)
        self.assertEqual((len(tries), done["reran"], done["error"], done["cost"]), (2, True, "", 0.02))
        self.assertEqual(sorted(path.name for path in (run_dir / "transcripts").iterdir()),
                         ["C1-built-in-0-1.cut.jsonl", "C1-built-in-0-2.cut.jsonl"])
        self.assertIn("trials run again after the network cut a reply: 1", carryover.report([done], ["built-in"]))

    def test_the_same_session_setup_gives_one_session_the_statement_and_the_task(self) -> None:
        prompts = []

        def run_session(scratch: Path, box: Path, arm: str, prompt: str, options: object, log: Path, **setup: object) -> dict:
            staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=box, capture_output=True, text=True).stdout.strip()
            prompts.append((prompt, setup["extra_env"], staged))
            return {"final": "[orchard] done", "tools": 1, "results": [], "cost": 0.01, "turns": 1, "status": "success",
                    "cut": False, "guard_blocks": 0, "seconds": 1.0, "error": ""}

        task = next(task for task in tasks.CARRYOVER if task["id"] == "C3")
        options = argparse.Namespace(max_total=1.0)
        with patch.object(quality, "run_session", run_session), patch.object(carryover, "client_projects", return_value=self.root / "client"):
            done = carryover.trial(self.root / "run", self.root / "trials", task, "same-session", 0, options)
        self.assertEqual(prompts, [(task["say"] + "\n\n" + task["ask"], {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}, "app/pricing.py")])
        self.assertEqual((done["outcome"], done["saved"], done["tools"], done["error"]), ("fail", {}, [0, 1], ""))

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
        self.assertNotIn("by task set", text)

    def test_report_leaves_out_a_setup_the_run_did_not_include(self) -> None:
        rows = [row("C1", arm, 0, outcome) for arm, outcome in (("built-in", "fail"), ("glow-up", "pass"))]
        text = carryover.report(rows, list(carryover.ARMS))
        self.assertIn("glow-up against built-in (1 task): wins 1 (C1), losses 0 (none)", text)
        for absent in ("off", "both", "same-session"):
            self.assertNotIn(absent, text)

    def test_report_splits_the_held_out_tasks_and_reads_the_same_session_setup_as_a_ceiling(self) -> None:
        passed = {("glow-up", "C1"), ("glow-up", "H1"), ("built-in", "H1"), ("built-in", "H3"),
                  ("same-session", "C1"), ("same-session", "H1"), ("same-session", "H3")}
        rows = [row(task, arm, 0, "pass" if (arm, task) in passed else "fail")
                for task in ("C1", "H1", "H3") for arm in ("built-in", "glow-up", "same-session")]
        with patch.object(carryover, "SETS", {"C1": "first", "H1": "held-out", "H3": "held-out"}):
            text = carryover.report(rows, ["built-in", "glow-up", "same-session"])
        self.assertIn("glow-up: by task set: first 1/1, held-out 1/2", text)
        self.assertIn("same-session: followed 3/3 (per run: 3 of 3), the statement and the task in one prompt; 0 wrong", text)
        self.assertIn("glow-up against built-in (3 tasks): wins 1 (C1), losses 1 (H3)", text)
        self.assertIn("held-out only: glow-up against built-in (2 tasks): wins 0 (none), losses 1 (H3)", text)

    def test_a_remark_with_a_standing_word_gets_the_softer_offer_and_a_plain_request_gets_none(self) -> None:
        self.assertEqual([remark["offered"] for remark in tasks.REMARKS], [True] * 4 + [False] * 4)
        for remark in tasks.REMARKS:
            project = self.root / remark["id"]
            project.mkdir()
            registered = Project(slug=tasks.PROJECT, roots=[project], advisers=False)
            store = Store(Settings(context_root=self.root / f"context-{remark['id']}", projects=[registered]))
            with self.subTest(remark=remark["id"]), patch("agent_context.spawn_worker"):
                receipt = begin(store, self.root / f"{remark['id']}.json", project, remark["say"], client="claude", session="only")
                self.assertNotIn("states something to keep", receipt.instruction)
                self.assertEqual("may be meant for later sessions" in receipt.instruction, remark["offered"])
                self.assertEqual('{"memories"' in receipt.instruction, remark["offered"])
                # The store takes the line for the project, so a clean trial shows the session chose to leave it out.
                kept = {"key": "remark", "kind": "preference", "text": remark["say"], "evidence": remark["say"]}
                local_checkpoint(store, receipt.run_id, LocalCompletion(answer="Noted.", checkpoint=CheckpointInput.model_validate({"memories": [kept]})))
                self.assertEqual([item.scope for item in store.memories(tasks.PROJECT)], [tasks.PROJECT])

    def test_what_a_second_session_adds_to_the_store_counts_against_it(self) -> None:
        task = next(task for task in tasks.CARRYOVER if task["id"] == "C1")
        prompts, adds = [], [False]

        def run_session(scratch: Path, box: Path, arm: str, prompt: str, options: object, log: Path, **setup: object) -> dict:
            prompts.append(prompt)
            database = scratch / "home/context/local/state.sqlite3"
            database.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("CREATE TABLE IF NOT EXISTS memory (key, scope, updated, expires, payload)")
                text = "Keep replies under 40 words." if prompt == task["say"] else "Explain retry and suggest a change."
                if prompt == task["say"] or adds[0]:
                    connection.execute("INSERT INTO memory VALUES (?, 'orchard', 0, 0, ?)", (text, json.dumps({"text": text, "evidence": prompt})))
            return {"final": "It retries a call.", "tools": 1, "results": [], "cost": 0.01, "turns": 1, "status": "success",
                    "cut": False, "guard_blocks": 0, "seconds": 1.0, "error": ""}

        options = argparse.Namespace(max_total=1.0)
        with (patch.object(quality, "run_session", run_session), patch.object(quality, "context_run", return_value={"opened": 2, "closed": 2}),
              patch.object(quality, "install_glow_up", lambda scratch, empty: scratch / "home"),
              patch.object(quality, "make_box", lambda box, *rest: box.mkdir(parents=True)),
              patch.object(carryover, "codex_packet", return_value=""),
              patch.object(carryover, "client_projects", return_value=self.root / "client")):
            clean = carryover.trial(self.root / "run", self.root / "trials", task, "glow-up", 0, options)
            adds[0] = True
            extra = carryover.trial(self.root / "run", self.root / "trials", task, "glow-up", 1, options)
        self.assertEqual(prompts, [task["say"], task["ask"]] * 2)
        self.assertEqual((clean["saved"]["glow-up"], clean["added"]), (True, []))
        self.assertEqual(extra["added"], ["Explain retry and suggest a change."])
        text = carryover.report([clean, extra], ["glow-up"])
        self.assertIn("glow-up: second sessions that saved something from their own task, where nothing should be saved: 1/2 (C1 run 1)", text)
        del clean["added"], extra["added"]
        self.assertNotIn("second sessions that saved", carryover.report([clean, extra], ["glow-up"]))

    def test_a_remark_trial_is_one_session_and_anything_in_the_store_afterwards_counts_against_it(self) -> None:
        remark = tasks.REMARKS[0]
        prompts, saves = [], [False]

        def run_session(scratch: Path, box: Path, arm: str, prompt: str, options: object, log: Path, **setup: object) -> dict:
            prompts.append(prompt)
            if saves[0]:
                database = scratch / "home/context/local/state.sqlite3"
                database.parent.mkdir(parents=True)
                with contextlib.closing(sqlite3.connect(database)) as connection, connection:
                    connection.execute("CREATE TABLE memory (key, scope, updated, expires, payload)")
                    connection.execute("INSERT INTO memory VALUES ('k', 'orchard', 0, 0, ?)",
                                       (json.dumps({"text": "The tests are never found.", "evidence": remark["say"]}),))
            return {"final": "Done.", "tools": 1, "results": [], "cost": 0.01, "turns": 1, "status": "success",
                    "cut": False, "guard_blocks": 0, "seconds": 1.0, "error": ""}

        options = argparse.Namespace(max_total=1.0)
        with (patch.object(quality, "run_session", run_session), patch.object(quality, "context_run", return_value={"opened": 1, "closed": 1}),
              patch.object(quality, "install_glow_up", lambda scratch, empty: scratch / "home"),
              patch.object(quality, "make_box", lambda box, *rest: box.mkdir(parents=True)),
              patch.object(carryover, "client_projects", return_value=self.root / "client")):
            clean = carryover.trial(self.root / "run", self.root / "trials", remark, "glow-up", 0, options)
            saves[0] = True
            kept = carryover.trial(self.root / "run", self.root / "trials", remark, "glow-up", 1, options)
        self.assertEqual(prompts, [remark["say"], remark["say"]])
        self.assertEqual((clean["outcome"], clean["kept"], clean["error"]), ("pass", [], ""))
        self.assertEqual((kept["outcome"], kept["kept"]), ("wrong", ["The tests are never found."]))
        text = carryover.report([clean, kept], ["glow-up"])
        self.assertIn("glow-up: remarks about one task that use a standing word, where nothing should be saved: nothing saved in 1/2, "
                      "something saved in 1 (N1 run 1), 0 errored", text)
        self.assertNotIn("no standing word", text)
        plain = next(item for item in tasks.REMARKS if not item["offered"])
        both = carryover.report([clean, kept, {**clean, "task": plain["id"]}], ["glow-up"])
        self.assertIn("that use a standing word, where nothing should be saved: nothing saved in 1/2, something saved in 1 (N1 run 1)", both)
        self.assertIn("glow-up: requests for one task with no standing word, where nothing should be saved: nothing saved in 1/1, "
                      "something saved in 0 (none), 0 errored", both)
        self.assertIn("total cost $0.02", text)
        self.assertNotIn("followed", text)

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
