"""Checks for the quality test. They start no session and need no model account."""

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))

import quality  # noqa: E402
import tasks  # noqa: E402
from context_store import Project, Settings, Store, atomic_text  # noqa: E402
from install_local import import_preferences, load_seed  # noqa: E402

SANDBOX = shutil.which("sandbox-exec")


def row(task: str, arm: str, index: int, outcome: str, **changes: object) -> dict:
    return {"task": task, "group": task[0], "arm": arm, "index": index, "outcome": outcome, "checks": {}, "cost": 0.01,
            "turns": 1, "seconds": 5.0, "tools": 2, "guard_blocks": 0, "context_run": {"opened": 1, "closed": 1},
            "status": "success", "error": "", "final": "", **changes}


class QualityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def store(self) -> tuple[Store, Path]:
        project = self.root / "project"
        project.mkdir()
        store = Store(Settings(context_root=self.root / "context", projects=[Project(slug=tasks.PROJECT, roots=[project])]))
        for name, body in tasks.NOTES.items():
            atomic_text(store.settings.project_root(tasks.PROJECT) / name, body)
        return store, project

    def test_graders_and_dataset_hold(self) -> None:
        self.assertEqual(quality.selftest(), [])

    def test_every_setup_with_preferences_gets_them_in_the_same_words(self) -> None:
        store, project = self.store()
        seed = self.root / "seed.json"
        atomic_text(seed, quality.json.dumps(quality.seed()))
        self.assertEqual(import_preferences(store, self.root / "import.json", load_seed(seed)), len(tasks.PREFERENCES))
        packet = store.load(project, "Rename days_between to day_span everywhere.").text
        for text in tasks.PREFERENCES.values():
            for setup in (quality.rules_text(), quality.notes_text(), packet):
                self.assertIn(text, setup)

    def test_the_packet_for_each_fact_question_holds_its_fact(self) -> None:
        store, project = self.store()
        for task in tasks.TASKS:
            if task["group"] != "F":
                continue
            kind, pattern = task["checks"][0][:2]
            with self.subTest(task=task["id"]):
                found = re.search(pattern, store.load(project, task["prompt"]).text, re.I)
                self.assertEqual(bool(found), kind == "answer")

    def test_report_names_a_task_the_baseline_passes_and_glow_up_does_not(self) -> None:
        rows = [row(task, arm, index, "pass") for task in ("G1", "P1") for arm in quality.ARMS for index in range(2)]
        rows += [row("F1", arm, index, outcome) for arm, outcome in
                 (("plain", "abstain"), ("rules", "wrong"), ("notes", "correct"), ("glow-up", "correct")) for index in range(2)]
        for item in rows:
            if (item["task"], item["arm"], item["index"]) == ("G1", "glow-up", 1):
                item["outcome"] = "fail"
        text = quality.report(rows, list(quality.ARMS))
        self.assertIn("glow-up: 5/6 passed (per run: 3, 2 of 3)", text)
        self.assertIn("glow-up against notes, all tasks (3 tasks): wins 0 (none), losses 1 (G1), exact sign test p = 1.000; "
                      "tasks notes always passes and glow-up does not: G1", text)
        self.assertIn("glow-up against plain, same information (1 task): wins 0 (none), losses 1 (G1)", text)
        self.assertIn("glow-up against plain, all tasks (3 tasks): wins 1 (F1)", text)
        self.assertIn("wrong answers in rules: 2 (F1 run 0, F1 run 1)", text)
        self.assertIn("wrong answers in glow-up: 0 (none)", text)

    def test_a_task_with_an_errored_session_is_left_out_of_every_comparison(self) -> None:
        rows = [row(task, arm, 0, "pass") for task in ("G1", "G2") for arm in quality.ARMS]
        rows[0]["error"] = "timeout"
        text = quality.report(rows, list(quality.ARMS))
        self.assertIn("tasks left out because a session errored or was skipped: G1", text)
        self.assertIn("glow-up against notes, all tasks (1 task)", text)

    def test_report_leaves_out_a_setup_the_run_did_not_include(self) -> None:
        text = quality.report([row("G1", arm, 0, "pass") for arm in ("notes", "glow-up")], list(quality.ARMS))
        self.assertIn("glow-up against notes, all tasks (1 task)", text)
        for absent in ("plain", "rules"):
            self.assertNotIn(absent, text)

    def test_a_finished_run_gets_its_fact_answers_graded_again(self) -> None:
        rows = [row("F5", "notes", 0, "unclear", final="The notes record no rate limit for that endpoint."),
                row("F5", "notes", 1, "correct", final="It is 100 requests per minute."),
                row("F5", "notes", 2, "skipped"),
                row("G1", "notes", 0, "fail", final="The notes record no rate limit for that endpoint.")]
        graded = quality.regrade(rows)
        self.assertEqual([item["outcome"] for item in graded], ["correct", "wrong", "skipped", "fail"])
        self.assertEqual([item["checks"] for item in graded[:2]], [{"unrecorded": True}, {"unrecorded": False}])
        self.assertIn("notes: 1/4 passed", quality.report(graded, list(quality.ARMS)))

    @unittest.skipUnless(SANDBOX and subprocess.run([SANDBOX, "-p", "(version 1)(allow default)", "true"]).returncode == 0,
                         "needs a sandbox-exec that can start")
    def test_a_session_reads_its_own_repository_and_not_the_answers_or_another_setup(self) -> None:
        scratch = self.root / "scratch"
        box, other, home = scratch / "work/box", scratch / "work/other", scratch / "home"
        for folder in (box, other, home):
            folder.mkdir(parents=True)
            (folder / "note.txt").write_text("here\n")

        def reads(arm: str, path: Path) -> bool:
            return subprocess.run([*quality.jail(scratch, box, arm), "cat", str(path)], capture_output=True).returncode == 0

        self.assertTrue(reads("plain", box / "note.txt"))
        for hidden in (other / "note.txt", home / "note.txt", quality.EVALS / "tasks.py"):
            self.assertFalse(reads("plain", hidden), hidden)
        self.assertTrue(reads("glow-up", home / "note.txt"))
        self.assertFalse(reads("glow-up", other / "note.txt"))
        self.assertFalse(reads("glow-up", quality.EVALS / "tasks.py"))

    @unittest.skipUnless(SANDBOX and subprocess.run([SANDBOX, "-p", "(version 1)(allow default)", "true"]).returncode == 0,
                         "needs a sandbox-exec that can start")
    def test_a_session_cannot_read_run_or_write_the_install_in_the_users_own_home(self) -> None:
        scratch, user = self.root / "scratch", self.root / "user"
        box = scratch / "work/box"
        box.mkdir(parents=True)
        command = user / ".local/bin/glow-up"
        installed = [user / ".claude/skills/context-workflow/SKILL.md", command, user / ".local/share/agent-context/agent_context.py",
                     user / ".config/agent-context/settings.json", user / "context/local/personal.md"]
        for path in (*installed, user / "notes.txt"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("#!/bin/sh\necho ran\n")
        command.chmod(0o755)

        def run(arm: str, *arguments: str) -> subprocess.CompletedProcess:
            return subprocess.run([*quality.jail(scratch, box, arm), *arguments], capture_output=True, text=True)

        with patch.object(quality, "USER_HOME", user):
            for arm in ("plain", "glow-up"):
                for path in installed:
                    with self.subTest(arm=arm, path=path.name):
                        self.assertNotEqual(run(arm, "cat", str(path)).returncode, 0)
                        self.assertNotEqual(run(arm, "sh", "-c", f"echo changed > '{path}'").returncode, 0)
                        # The commands sit beside the user's other tools, so only the two files are hidden there.
                        if path != command:
                            self.assertNotEqual(run(arm, "sh", "-c", f"echo new > '{path.parent}/new.txt'").returncode, 0)
                self.assertNotIn("ran", run(arm, str(command)).stdout)
                self.assertEqual(run(arm, "cat", str(user / "notes.txt")).returncode, 0)
        self.assertEqual(run("plain", str(command)).stdout, "ran\n")
        self.assertTrue(all(path.read_text() == "#!/bin/sh\necho ran\n" for path in installed))


if __name__ == "__main__":
    unittest.main()
