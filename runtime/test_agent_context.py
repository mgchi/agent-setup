"""Behavioral checks for lead continuity and bounded automatic work."""

import base64
import concurrent.futures
import contextlib
import io
import itertools
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

from context_store import Capture, Cooldown, LocalAdapter, Memory, Project, Settings, Store, atomic_text, digest, load_settings, lock, save_model
from agent_context import (
    CONTINUATION, GUARD_SECONDS, OUT_OF_TIME, VERSION, Advice, CheckpointInput, HookInput, LocalCompletion, MemoryDraft, PhaseResult, UnknownRun, runs_hook,
    add_project, begin, brief_status, call_provider, check_advisers, checkpoint, cli_command, collect, first_project_prompt, hook, list_advisers, main, parser, read_run, release,
    adviser_stats, client_version, cooldown_seconds, finish, local_checkpoint, provider_slot, refresh, review, run_adapter, run_path, select_providers, set_adviser, update_toolkit, version_text, worker,
)
from disclosure import DisclosureError
from team_runtime import ADVISER_DEFAULTS, Outcome, Provider
from tool_privacy import denial


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.settings_path = self.root / "settings.json"
        self.providers = [Provider(name=name, command=("unused",), model=name, effort="max")
                          for name in ("claude", "codex")]
        self.cwd = self.root / "project"
        self.cwd.mkdir()
        self.store = Store(Settings(context_root=self.root / "context", providers=self.providers, max_runs=1,
                                   projects=[Project(slug="example", roots=[self.cwd])]))
        self.spawn = patch("agent_context.spawn_worker")
        self.spawner = self.spawn.start()
        self.addCleanup(self.spawn.stop)

    def start(self, prompt: str = "Plan the database migration.", turn: str = "") -> str:
        return begin(self.store, self.settings_path, self.cwd, prompt,
                     client="codex", session="session", turn=turn).run_id

    def test_project_overrides_inherit_reset_and_prompt_precedence(self) -> None:
        save_model(self.settings_path, self.store.settings)
        with patch("agent_context.client_version", return_value=""):
            set_adviser(self.settings_path, "codex", model="global", effort="medium")
            result = set_adviser(self.settings_path, "codex", effort="high", slug="example")
            self.assertEqual(result.advisers[1].project_fields, ["effort"])
            settings = load_settings(self.settings_path)
            effective = select_providers(settings, "example", "team: codex")[0]
            self.assertEqual((effective.model, effective.effort), ("global", "high"))
            self.assertEqual(select_providers(settings, "example", "team: codex\nteam-codex-effort: low")[0].effort, "low")
            before = self.settings_path.read_bytes()
            with self.assertRaises(ValueError):
                set_adviser(self.settings_path, "codex", effort="hihg")
            self.assertEqual(before, self.settings_path.read_bytes())
            result = set_adviser(self.settings_path, "codex", reset=True, slug="example")
            self.assertEqual((result.advisers[1].effort, result.advisers[1].project_fields), ("medium", []))

    def test_slot_limit_preserves_first_lock_and_custom_cooldown(self) -> None:
        self.store.settings.adviser_concurrency = {"codex": 2}
        self.store.settings.adviser_cooldowns = {"quota": 1800}
        with lock(self.store.local / "provider-codex.lock"), provider_slot(self.store, "codex"):
            with self.assertRaises(BlockingIOError), provider_slot(self.store, "codex"):
                self.fail("overbooked")
            with provider_slot(self.store, "claude"):
                self.assertEqual(cooldown_seconds("quota", self.store.settings), 1800)

    def test_long_wait_resumes_one_deadline_and_counts_late_and_busy_outcomes(self) -> None:
        run_id = self.start()
        directory = run_path(self.store, run_id)
        now = [time.time()]
        self.store.settings.adviser_wait = 300
        def advance(seconds):
            now[0] += seconds
        with lock(directory / "assessment.lock"), patch("agent_context.time.time", side_effect=lambda: now[0]), \
                patch("agent_context.time.monotonic", side_effect=lambda: now[0]), patch("agent_context.time.sleep", side_effect=advance):
            for remaining in (210, 120, 30, 0):
                result = collect(self.store, run_id, None)
                self.assertEqual(result.wait_again, bool(remaining))
                self.assertAlmostEqual(result.wait_remaining_seconds, remaining, places=2)
            done = result.assessment.model_copy(update={"status": "complete", "outcomes": [
                Outcome(ok=True, received_at=now[0]+2), Outcome(ok=False, kind="busy")]})
            save_model(directory / "assessment.json", done)
            atomic_text(directory / "checkpoint.json", json.dumps({"completed": now[0]+1}))
            self.assertFalse(collect(self.store, run_id, None).wait_again)
        stats = adviser_stats(self.store, "example")
        self.assertEqual((stats.successful_replies, stats.busy, stats.successful_after_wait, stats.successful_after_checkpoint), (1, 1, 1, 1))

    def event(self, name: str, **values: object) -> HookInput:
        return HookInput.model_validate({"session_id": "session", "cwd": str(self.cwd),
                                        "hook_event_name": name, **values})

    def hook_command(self, event: HookInput, spent: float = 0.0) -> str:
        """What the hook command prints for one event, as a client would run it, `spent` seconds after it started."""
        save_model(self.settings_path, self.store.settings)
        arguments = ["glow-up", "--settings", str(self.settings_path), "hook", "--client", "claude"]
        with patch.object(sys, "argv", arguments), patch.object(sys, "stdin", io.StringIO(event.model_dump_json())), \
                patch("agent_context.STARTED", time.monotonic() - spent), contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(main(), 0)
        return printed.getvalue().strip()

    def hook_process(self, limit: float, sent: str | None, setup: str = "") -> str:
        """What the hook prints in a process of its own, `limit` seconds after `setup` ran. `sent` of None leaves its input open."""
        save_model(self.settings_path, self.store.settings)
        program = (f"import signal\nimport time\nimport agent_context\n{setup}\n"
                   f"agent_context.STARTED, agent_context.GUARD_SECONDS = time.monotonic(), {limit}\n"
                   "raise SystemExit(agent_context.main())")
        command = [sys.executable, "-B", "-c", program, "--settings", str(self.settings_path), "hook", "--client", "claude"]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, cwd=Path(__file__).parent) as running:
            try:
                if sent is None:
                    running.wait(8)
                    printed, errors = running.stdout.read(), running.stderr.read()
                else:
                    printed, errors = running.communicate(sent, 8)
            except subprocess.TimeoutExpired:
                running.kill()
                self.fail("The hook gave no answer within 8 seconds.")
        self.assertEqual(running.returncode, 0, errors)
        return printed

    def stall(self, afterwards: Exception | str = "", longest: float = 5) -> tuple[Callable[..., str], Callable[[int], None], list[int]]:
        """A guard that stays busy until the process would have ended, the stand-in for that end, and the exit codes it saw."""
        ended: list[int] = []

        def stalled(*arguments: object) -> str:
            # The end can come from a signal handler on this thread, so the wait holds no lock that the end would need.
            give_up = time.monotonic() + longest
            while not ended and time.monotonic() < give_up:
                time.sleep(0.01)
            if isinstance(afterwards, Exception):
                raise afterwards
            return afterwards

        return stalled, ended.append, ended

    def test_one_failed_adviser_preserves_successful_advice(self) -> None:
        run_id = self.start()
        signature = read_run(self.store, run_id).prompt_hash
        advice = Advice(recommendation="Check the migration rollback.", findings=[], checks=[], uncertainty="")

        def invoke_provider(store: Store, provider: Provider, prompt: str, directory: Path) -> Outcome:
            if provider.name == "claude":
                raise RuntimeError("quota exhausted")
            return Outcome(ok=True, kind="success", text=advice.model_dump_json())

        with patch("agent_context.call_provider", side_effect=invoke_provider):
            worker(self.store, run_id, "assessment", signature)
        result = collect(self.store, run_id)
        self.assertIsNotNone(result.assessment)
        assert result.assessment is not None
        self.assertEqual(result.assessment.status, "complete")
        self.assertEqual(sum(item.ok for item in result.assessment.outcomes), 1)
        self.assertTrue(any("migration rollback" in item.text for item in result.assessment.outcomes))
        self.assertTrue(any(item.kind == "worker-error" for item in result.assessment.outcomes))

    def test_blocked_assessment_needs_an_explicit_sanitized_review_request(self) -> None:
        run_id = self.start("Public " * 5000 + "sk-" + "a" * 30)
        self.spawner.assert_not_called()
        result = collect(self.store, run_id)
        assert result.assessment is not None
        self.assertTrue(any(item.kind == "disclosure" for item in result.assessment.outcomes))
        with self.assertRaisesRegex(DisclosureError, "sanitized-request-required"):
            review(self.store, self.settings_path, run_id, "Candidate")
        review(self.store, self.settings_path, run_id, "Candidate", request="Review safe behavior.")
        self.spawner.assert_called_once()

    def test_selected_repository_evidence_reaches_review_only_with_both_opt_ins(self) -> None:
        def git_command(*args):
            subprocess.run(["git", "-C", str(self.cwd), *args], check=True, capture_output=True)
        git_command("init", "-q")
        atomic_text(self.cwd / "public code.py", "print('committed version')\n")
        atomic_text(self.cwd / ".env.local", "synthetic fixture")
        atomic_text(self.cwd / "notes.txt", "sk-" + "a" * 40)
        atomic_text(self.cwd / "private/data.md", "Confidential")
        atomic_text(self.cwd / "large.txt", "a" * 18001)
        (self.cwd / "pointer").symlink_to("public code.py")
        git_command("add", "--force", ".")
        git_command("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "Fixture files")
        self.store.settings.projects[0].privacy_roots = [self.cwd / "private"]
        save_model(self.settings_path, self.store.settings)
        run_id = self.start()
        self.spawner.reset_mock()

        def with_file(name):
            return review(self.store, self.settings_path, run_id, "Review the change.", repo_files=[Path(name)])
        with self.assertRaisesRegex(DisclosureError, "disabled"):
            with_file("public code.py")
        add_project(self.settings_path, "example", self.cwd, adviser_access="selected-files")
        self.store = Store(load_settings(self.settings_path))
        for name in (".env.local", "pointer", "private/data.md", "notes.txt", "../outside", "large.txt", "missing.txt"):
            with self.subTest(name=name), self.assertRaises(DisclosureError):
                with_file(name)
        self.spawner.assert_not_called()
        atomic_text(self.cwd / "public code.py", "uncommitted working copy")
        result = with_file("public code.py")
        bundle = json.loads((Path(result.directory) / f"input-{result.review.signature}.json").read_text())
        self.assertIn("committed version", bundle["evidence"])
        self.assertNotIn("working copy", bundle["evidence"])
        self.spawner.assert_called_once()

    def test_review_scans_and_signs_complete_inputs(self) -> None:
        run_id = self.start()
        first = review(self.store, self.settings_path, run_id, "safe " * 3000 + "first")
        second = review(self.store, self.settings_path, run_id, "safe " * 3000 + "second")
        assert first.review is not None and second.review is not None
        self.assertNotEqual(first.review.signature, second.review.signature)
        for target in ("answer", "request", "evidence"):
            secret = "public " * 5000 + "sk-" + "b" * 30
            evidence = self.store.local / "evidence.txt"
            evidence.write_text(secret if target == "evidence" else "Public evidence")
            with self.subTest(target=target), self.assertRaisesRegex(DisclosureError, "provider-token"):
                review(self.store, self.settings_path, run_id,
                       secret if target == "answer" else "Candidate",
                       request=secret if target == "request" else "Request", evidence=[evidence])

    def test_provider_raw_logs_are_removed_on_success_and_exception(self) -> None:
        for fail in (False, True):
            directory = self.store.local / f"provider-test-{fail}"
            attempt = directory / "attempt-1"
            attempt.mkdir(parents=True)
            for name in ("stdout.jsonl", "stderr.log"):
                (attempt / name).write_text("Synthetic provider output")
            advice = Advice(recommendation="Check behavior", findings=[], checks=[], uncertainty="")
            with self.subTest(fail=fail), patch("agent_context.invoke") as invoke:
                if fail:
                    invoke.side_effect = RuntimeError("Synthetic interruption")
                    with self.assertRaises(RuntimeError):
                        call_provider(self.store, self.providers[0], "Safe request", directory)
                else:
                    invoke.return_value = Outcome(ok=True, kind="success", text=advice.model_dump_json())
                    self.assertTrue(call_provider(self.store, self.providers[0], "Safe request", directory).ok)
            for name in ("stdout.jsonl", "stderr.log"):
                self.assertFalse((attempt / name).exists())

    def test_malformed_expired_and_abandoned_workers_terminate(self) -> None:
        for failure in ("malformed", "expired", "abandoned"):
            with self.subTest(failure=failure):
                run_id = self.start(turn=failure)
                run = read_run(self.store, run_id)
                path = run_path(self.store, run_id) / "assessment.json"
                if failure == "malformed":
                    atomic_text(path, "{broken")
                else:
                    result = PhaseResult(run_id=run_id, phase="assessment", signature=run.prompt_hash,
                        status="pending", created=time.time() - 60, started=time.time() - 30,
                        deadline=time.time() - 1 if failure == "expired" else time.time() + 60,
                        outcomes=[Outcome(ok=True, kind="success", text="Completed advice")])
                    save_model(path, result)
                receipt = collect(self.store, run_id)
                assert receipt.assessment is not None
                self.assertEqual(receipt.assessment.status, "complete")
                self.assertTrue(any(not item.ok for item in receipt.assessment.outcomes))
                if failure != "malformed":
                    self.assertTrue(any(item.text == "Completed advice" for item in receipt.assessment.outcomes))

    def test_concurrent_reviews_spawn_only_one_worker(self) -> None:
        run_id = self.start()
        self.spawner.reset_mock()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            calls = [pool.submit(review, self.store, self.settings_path, run_id, "Candidate") for _ in range(4)]
            receipts = [call.result() for call in calls]
        self.assertEqual(self.spawner.call_count, 1)
        self.assertEqual(len({value.review.signature for value in receipts if value.review}), 1)

    def test_cleanup_cannot_remove_active_work(self) -> None:
        run_id = self.start()
        directory = run_path(self.store, run_id)
        state = PhaseResult(run_id=run_id, phase="assessment", signature=read_run(self.store, run_id).prompt_hash,
                            status="complete")
        save_model(directory / "assessment.json", state)
        with lock(directory / "active.lock", shared=True):
            os.utime(directory, (1, 1))
            self.store.prune()
            self.assertTrue(directory.exists())
        os.utime(directory, (1, 1))
        self.store.prune()
        self.assertFalse(directory.exists())

    def test_repeated_delivery_deduplicates_but_new_turn_repeats(self) -> None:
        first = self.start(turn="turn-1")
        self.assertEqual(first, self.start(turn="turn-1"))
        second = self.start(turn="turn-2")
        self.assertNotEqual(first, second)
        checkpoint(self.store, second, CheckpointInput())
        self.assertEqual(second, self.start(turn="turn-2"))
        self.assertNotEqual(second, self.start())

    def test_readiness_needs_a_project_prompt_and_confirms_each_client_once(self) -> None:
        def status(client=None):
            return brief_status(self.store, self.settings_path, self.cwd, client)
        prompt = "Describe the current project."
        self.start(prompt, turn="first")
        hook(self.store, self.settings_path, self.event("SessionStart"), "codex")
        for client, text in (("manual", prompt), ("codex", "context: personal"), ("claude", "")):
            output = json.loads(hook(self.store, self.settings_path, self.event("UserPromptSubmit", prompt=text), client))
            self.assertNotIn("systemMessage", output)
        self.assertIn("Waiting", status())
        submit = self.event("UserPromptSubmit", prompt=prompt, turn_id="real")
        for client in ("codex", "claude"):
            self.assertIn("Waiting", status(client))
            first = json.loads(hook(self.store, self.settings_path, submit, client))
            self.assertEqual(first["systemMessage"], "Project context loaded for example. You're ready.")
            self.assertIn("Context workflow receipt", first["hookSpecificOutput"]["additionalContext"])
            self.assertIn("Project prompt received", status(client))
            second = json.loads(hook(self.store, self.settings_path, submit, client))
            self.assertNotIn("systemMessage", second)
        self.assertIn("Claude Code, Codex", status())
        self.assertIn("Waiting", brief_status(self.store, self.root / "other-settings.json", self.cwd))
        self.assertIn("Personal context only", brief_status(self.store, self.settings_path, self.root))

    def test_concurrent_first_prompt_and_unwritable_receipt(self) -> None:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            first = list(pool.map(lambda _: first_project_prompt(self.settings_path, "example", "claude"), range(4)))
        self.assertEqual(first.count(True), 1)
        with patch("agent_context.first_project_prompt", side_effect=PermissionError()):
            response = json.loads(hook(self.store, self.settings_path, self.event("UserPromptSubmit", prompt="Hello"), "codex"))
        self.assertIn("could not be saved", response["systemMessage"])
        self.assertIn("Context workflow receipt", response["hookSpecificOutput"]["additionalContext"])
        self.assertIn("Waiting", brief_status(self.store, self.settings_path, self.cwd, "codex"))

    def test_the_receipt_names_the_skill_in_the_home_it_was_installed_into(self) -> None:
        home = self.root / "another-home"
        with patch("agent_context.installed_cli", return_value=home / ".local/bin/glow-up"):
            response = json.loads(hook(self.store, self.settings_path, self.event("UserPromptSubmit", prompt="Hello"), "claude"))
        context = response["hookSpecificOutput"]["additionalContext"]
        self.assertIn(f"Load {home / '.claude/skills/context-workflow/SKILL.md'} once", context)
        self.assertNotIn("~/.claude", context)

    def test_a_saved_entry_leaves_a_local_read_of_a_file_that_repeats_it_open(self) -> None:
        words = "I prefer " + " ".join(f"savedline{number:03d}" for number in range(26))
        run_id = self.start(words)
        self.store.remember(Memory(key="made-up", kind="preference", scope="personal", text="Keep the made-up words.",
                                   evidence=words, source=f"session:{run_id}", run_id=run_id))
        note = self.cwd / "lesson.md"
        note.write_text(f"My own notes.\n{words}\n")
        read = self.event("PreToolUse", tool_name="Read", tool_input={"file_path": str(note)})
        self.assertEqual(hook(self.store, self.settings_path, read, "codex"), "")
        upload = self.event("PreToolUse", tool_name="upload", tool_input={"path": str(note)})
        self.assertIn("private-context", hook(self.store, self.settings_path, upload, "codex"))

    def test_a_guard_that_runs_out_of_time_refuses_the_call(self) -> None:
        commit = self.event("PreToolUse", tool_name="Bash", tool_input={"command": "git commit -m Public"})
        # Whatever the guard does once its time is up, the refusal stays the only answer.
        for afterwards in (RuntimeError("The guard failed late."), "refused by the guard", ""):
            stalled, end, ended = self.stall(afterwards)
            with self.subTest(afterwards=afterwards), patch("agent_context.GUARD_SECONDS", 0.2), \
                    patch("agent_context.guard", side_effect=stalled), patch("agent_context.os._exit", side_effect=end):
                reason = json.loads(self.hook_command(commit))["hookSpecificOutput"]["permissionDecisionReason"]
                self.assertIn("guard-time-limit", reason)
                self.assertIn("ran out of time", reason)
                self.assertEqual(ended, [0])

    def test_the_limit_counts_from_the_start_of_the_process(self) -> None:
        commit = self.event("PreToolUse", tool_name="Bash", tool_input={"command": "git commit -m Public"})
        # Under load, starting up takes most of the limit before the guard runs, or more than all of it.
        for spent in (2.0, 60.0):
            stalled, end, ended = self.stall(longest=1.5)
            with self.subTest(spent=spent), patch("agent_context.GUARD_SECONDS", 2.2), \
                    patch("agent_context.guard", side_effect=stalled), patch("agent_context.os._exit", side_effect=end):
                self.assertIn("guard-time-limit", self.hook_command(commit, spent))
                self.assertEqual(ended, [0])

    def test_every_call_the_commit_check_reads_is_time_limited(self) -> None:
        hidden = base64.b64encode(b"git commit --message Public words").decode()
        calls = (("Bash", {"command": "git push"}), ("Bash", {"command": "git status && git comm''it -m Public"}),
                 ("Bash", {"command": "git \\\ncommit -m Public"}), ("Bash", {"command": "git rebase --continue"}),
                 ("Bash", {"command": f"echo {hidden}"}), ("Monitor", {"command": "git commit -m Public"}),
                 ("shell", {"command": ["git", "commit", "-m", "Public"]}), ("mcp__terminal__local_shell", {"cmd": ["git", "push"]}))
        for tool, given in calls:
            stalled, end, ended = self.stall()
            with self.subTest(tool=tool, given=given), patch("agent_context.GUARD_SECONDS", 0.2), \
                    patch("agent_context.guard", side_effect=stalled), patch("agent_context.os._exit", side_effect=end):
                self.assertIn("guard-time-limit", self.hook_command(self.event("PreToolUse", tool_name=tool, tool_input=given)))
                self.assertEqual(ended, [0])

    def test_a_call_with_no_commit_or_push_keeps_the_hooks_whole_limit(self) -> None:
        def slow(*arguments: object) -> str:
            time.sleep(0.6)
            return "refused by the guard"

        # The second names a large file, the third only reads git, and the last holds the words in a tool that runs nothing.
        calls = (("Read", {"file_path": str(self.cwd / "notes.md")}), ("Bash", {"command": "ffmpeg -i clip.mov clip.mp4"}),
                 ("Bash", {"command": "git status"}), ("Write", {"file_path": str(self.cwd / "notes.md"), "content": "git commit -m Public"}))
        for tool, given in calls:
            with self.subTest(tool=tool, given=given), patch("agent_context.GUARD_SECONDS", 0.2), \
                    patch("agent_context.guard", side_effect=slow), patch("agent_context.os._exit") as ended:
                self.assertEqual(self.hook_command(self.event("PreToolUse", tool_name=tool, tool_input=given)), "refused by the guard")
                ended.assert_not_called()

    def test_a_wait_on_the_database_does_not_hold_up_the_refusal(self) -> None:
        commit = self.event("PreToolUse", tool_name="Bash", tool_input={"command": "git commit -m Public"})
        holder = sqlite3.connect(self.store.db, isolation_level=None)
        self.addCleanup(holder.close)
        holder.execute("BEGIN EXCLUSIVE")
        started = time.monotonic()
        # A process of its own: the refusal has to reach the pipe before the process ends.
        printed = self.hook_process(1.0, commit.model_dump_json())
        waited = time.monotonic() - started
        holder.execute("ROLLBACK")
        self.assertIn("guard-time-limit", json.loads(printed)["hookSpecificOutput"]["permissionDecisionReason"])
        # The store waits 5 seconds for a held database before it gives up.
        self.assertLess(waited, 4)

    def test_one_long_pattern_match_does_not_hold_up_the_refusal(self) -> None:
        commit = self.event("PreToolUse", tool_name="Bash", tool_input={"command": "git commit -m Public"})
        # A match that would run for years, and while it runs no other thread of the process does.
        busy = "import re\nagent_context.guard = lambda *given: re.search('(a+)+$', 'a' * 64 + '!') or ''"
        # A client can start the hook with the alarm signal blocked or ignored.
        for handed_down in ("", "signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})",
                            "signal.signal(signal.SIGALRM, signal.SIG_IGN)"):
            with self.subTest(handed_down=handed_down):
                printed = self.hook_process(1.0, commit.model_dump_json(), f"{busy}\n{handed_down}")
                self.assertIn("guard-time-limit", json.loads(printed)["hookSpecificOutput"]["permissionDecisionReason"])

    def test_input_that_never_ends_is_refused(self) -> None:
        printed = self.hook_process(1.0, None)
        self.assertIn("guard-time-limit", json.loads(printed)["hookSpecificOutput"]["permissionDecisionReason"])

    def test_an_answer_being_written_when_the_limit_passes_stays_the_only_answer(self) -> None:
        lead = threading.current_thread()

        def write_slowly(*values: object, **options: object) -> None:
            if threading.current_thread() is lead:
                time.sleep(0.8)
            print(*values, **options)

        commit = self.event("PreToolUse", tool_name="Bash", tool_input={"command": "git commit -m Public"})
        with patch("agent_context.GUARD_SECONDS", 0.3), patch("agent_context.guard", return_value="refused by the guard"), \
                patch("agent_context.print", side_effect=write_slowly, create=True), patch("agent_context.os._exit") as ended:
            self.assertEqual(self.hook_command(commit), "refused by the guard")
        ended.assert_not_called()

    def test_a_guard_that_answers_in_time_keeps_its_answer_and_leaves_no_timer(self) -> None:
        calls = (("Read", {"file_path": str(self.cwd / "notes.md")}), ("Bash", {"command": "git commit -m Public"}))
        alarm = signal.getsignal(signal.SIGALRM)
        for (tool, given), answer in itertools.product(calls, ("", "refused by the guard")):
            with self.subTest(tool=tool, answer=answer), patch("agent_context.guard", return_value=answer), \
                    patch("agent_context.GUARD_SECONDS", 30):
                self.assertEqual(self.hook_command(self.event("PreToolUse", tool_name=tool, tool_input=given)), answer)
            # A timer left running would keep the hook process alive until the limit.
            for thread in threading.enumerate():
                if isinstance(thread, threading.Timer):
                    thread.join(1)
                    self.assertFalse(thread.is_alive())
            # An alarm left set would end whatever runs in this process next.
            self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))
            self.assertIs(signal.getsignal(signal.SIGALRM), alarm)

    def test_only_a_tool_call_is_time_limited(self) -> None:
        def slow(*arguments: object, **options: object) -> str:
            time.sleep(0.6)
            return ""

        # The second is the report of a commit that has already run.
        events = (self.event("UserPromptSubmit", prompt="Hello"),
                  self.event("PostToolUse", tool_name="Bash", tool_input={"command": "git commit -m Public"}))
        for event in events:
            with self.subTest(event=event.hook_event_name), patch("agent_context.GUARD_SECONDS", 0.2), \
                    patch("agent_context.hook", side_effect=slow), patch("agent_context.os._exit") as ended:
                self.assertEqual(self.hook_command(event), "")
                ended.assert_not_called()

    def test_the_refusal_is_in_time_when_starting_up_outlasts_the_limit(self) -> None:
        save_model(self.settings_path, self.store.settings)
        slow = self.root / "slow-start"
        slow.mkdir()
        # A stand-in for a start stretched by load: the first import after the entry file notes its start sleeps.
        (slow / "argparse.py").write_text(
            "import importlib.util\nimport sys\nimport sysconfig\nimport time\n"
            "time.sleep(20)\n"
            "found = importlib.util.spec_from_file_location('argparse', sysconfig.get_path('stdlib') + '/argparse.py')\n"
            "module = importlib.util.module_from_spec(found)\nfound.loader.exec_module(module)\nsys.modules['argparse'] = module\n")
        read = self.event("PreToolUse", tool_name="Read", tool_input={"file_path": str(self.cwd / "notes.md")})
        command = [sys.executable, "-B", str(Path(__file__).with_name("agent_context.py")),
                   "--settings", str(self.settings_path), "hook", "--client", "claude"]
        started = time.monotonic()
        done = subprocess.run(command, input=read.model_dump_json(), capture_output=True, text=True, timeout=40,
                              env={**os.environ, "PYTHONPATH": str(slow)}, cwd=self.root)
        waited = time.monotonic() - started
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("guard-time-limit", json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"])
        # Claude Code runs the call unchecked once the hook has been silent for 10 seconds.
        self.assertLess(waited, 9.5)

    def test_a_hook_sets_its_alarm_before_it_loads_the_rest_and_no_other_command_sets_one(self) -> None:
        told = self.root / "told-start"
        told.mkdir()
        # The first import after the entry file's own start says what it finds and ends the process.
        (told / "argparse.py").write_text(
            "import json\nimport signal\n"
            "print(json.dumps({'left': signal.getitimer(signal.ITIMER_REAL)[0],\n"
            "                  'blocked': signal.SIGALRM in signal.pthread_sigmask(signal.SIG_BLOCK, []),\n"
            "                  'handler': getattr(signal.getsignal(signal.SIGALRM), '__name__', '')}))\n"
            "raise SystemExit(0)\n")
        entry = str(Path(__file__).with_name("agent_context.py"))

        def found(arguments: list[str], handed_down: str = "") -> dict[str, float | bool | str]:
            program = (f"import os\nimport signal\nimport sys\n{handed_down}\n"
                       "os.execv(sys.executable, [sys.executable, '-B', *sys.argv[1:]])")
            done = subprocess.run([sys.executable, "-B", "-c", program, entry, *arguments], stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=20, env={**os.environ, "PYTHONPATH": str(told)}, cwd=self.root)
            return json.loads(done.stdout)

        as_a_hook = ["--settings", str(self.settings_path), "hook", "--client", "claude"]
        # A client can start the hook with the alarm signal blocked or ignored, and both outlast the start of a program.
        for handed_down in ("", "signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})",
                            "signal.signal(signal.SIGALRM, signal.SIG_IGN)"):
            with self.subTest(handed_down=handed_down):
                state = found(as_a_hook, handed_down)
                self.assertTrue(0 < state["left"] <= GUARD_SECONDS, state)
                self.assertFalse(state["blocked"])
                self.assertEqual(state["handler"], "refuse_before_ready")
        # Any other command may take as long as it needs.
        self.assertEqual(found(["--settings", str(self.settings_path), "status"])["left"], 0)

    def test_the_early_refusal_is_the_guards_own_and_only_a_hook_gets_it(self) -> None:
        self.assertEqual(OUT_OF_TIME.decode(), denial("guard-time-limit") + "\n")
        runs = ((["--settings", "settings.json", "hook", "--client", "claude"], True), (["hook", "--client", "codex"], True),
                (["--settings", "settings.json", "status"], False), (["--settings", "hook", "status"], False),
                (["load", "--prompt", "hook"], False), (["--settings", "settings.json"], False), ([], False))
        for arguments, timed in runs:
            with self.subTest(arguments=arguments):
                self.assertEqual(runs_hook(arguments), timed)

    def test_help_and_the_registration_hint_name_the_command(self) -> None:
        self.assertTrue(parser().format_usage().startswith("usage: glow-up "))
        self.assertIn("glow-up project add", brief_status(self.store, self.settings_path, self.root))

    def test_version_names_the_release_and_the_installed_commit(self) -> None:
        runtime = self.root / "runtime"
        self.assertEqual(version_text(runtime), f"glow-up {VERSION}")
        atomic_text(runtime / "installation.json", json.dumps({"revision": "0123456789abcdef"}))
        self.assertEqual(version_text(runtime), f"glow-up {VERSION} (0123456)")
        said = io.StringIO()
        with contextlib.redirect_stdout(said), self.assertRaises(SystemExit) as stopped:
            parser().parse_args(["--version"])
        self.assertEqual(stopped.exception.code, 0)
        self.assertTrue(said.getvalue().startswith(f"glow-up {VERSION}"))

    def test_completion_instructions_use_the_launcher_of_the_running_installation(self) -> None:
        runtime = self.root / ".local/share/agent-context/tool_privacy.py"
        with patch("tool_privacy.__file__", str(runtime)):
            self.assertIn(str(self.root / ".local/bin/glow-up"), cli_command(self.settings_path))

    def test_team_directives_after_an_unclosed_tag_are_honored(self) -> None:
        self.assertEqual(len(read_run(self.store, self.start(turn="default")).providers), 2)
        run_id = self.start("Return Vec<String> from the parser.\nteam: off", turn="generic")
        self.assertEqual(read_run(self.store, run_id).providers, [])
        run_id = self.start("Render a <br> between rows.\nteam: codex\nteam-codex-effort: low", turn="break")
        self.assertEqual([(item.name, item.effort) for item in read_run(self.store, run_id).providers], [("codex", "low")])

    def test_stop_continues_once_and_synthetic_reminder_is_not_evidence(self) -> None:
        run_id = self.start()
        self.spawner.reset_mock()
        response = hook(self.store, self.settings_path, self.event("Stop", last_assistant_message="Candidate"), "codex")
        self.assertEqual(json.loads(response)["decision"], "block")
        self.assertEqual(hook(self.store, self.settings_path, self.event("Stop"), "codex"), "")
        reminder = self.event("UserPromptSubmit", prompt=CONTINUATION + " I prefer lengthy output.")
        hook(self.store, self.settings_path, reminder, "codex")
        captured = self.store.captured(run_id)
        assert captured is not None
        self.assertNotIn("I prefer lengthy", captured.prompt)
        self.assertEqual(self.store.status(self.cwd).capture_count, 1)
        self.spawner.assert_not_called()

    def test_checkpointed_run_stops_without_a_review(self) -> None:
        run_id = self.start()
        self.assertTrue(read_run(self.store, run_id).providers)
        checkpoint(self.store, run_id, CheckpointInput())
        self.assertEqual(hook(self.store, self.settings_path, self.event("Stop", last_assistant_message="Answer"), "codex"), "")

    def test_no_adviser_completion_through_cli_and_hooks(self) -> None:
        decision = "We decided to retain the draft."
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        receipt = begin(self.store, self.settings_path, self.cwd, decision, client="codex", session="session")
        self.assertIn("--local-file", receipt.instruction)
        self.assertNotIn("collect", receipt.instruction)
        reminder = json.loads(hook(self.store, self.settings_path, self.event("Stop"), "codex"))
        self.assertIn("--local-file", reminder["reason"])
        self.assertNotIn("collect", reminder["reason"])
        directory = Path(receipt.directory)
        bundle = directory / "task-inputs/local.json"
        atomic_text(bundle, json.dumps({"answer": "The draft is retained.", "evidence": "Fixture check passed.",
                    "checkpoint": {"memories": [{"key": "draft", "kind": "decision", "scope": "example",
                                                "text": decision, "evidence": decision}]}}))
        args = ["agent-context", "--settings", str(self.settings_path), "checkpoint", "--run", receipt.run_id, "--local-file", str(bundle)]
        other = self.root / "local.json"
        other.write_bytes(bundle.read_bytes())
        with patch.object(sys, "argv", [*args[:-1], str(other)]), contextlib.redirect_stderr(io.StringIO()):
            self.assertNotEqual(main(), 0)
        self.assertFalse((directory / "checkpoint.json").exists())
        for _ in range(2):
            with patch.object(sys, "argv", args), contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(), 0)
                self.assertEqual(json.loads(output.getvalue())["memory_keys"], ["draft"])
        self.assertTrue(finish(self.store, receipt.run_id)["done"])
        self.assertIn(decision, self.store.load(self.cwd, "draft").text)
        self.assertFalse(any(directory.glob("input-*.json")))
        self.assertFalse(any(directory.glob("review-*.json")))
        self.assertFalse((directory / "latest-review").exists())
        self.spawner.assert_not_called()
        self.assertEqual(hook(self.store, self.settings_path, self.event("Stop"), "codex"), "")

    def test_a_stated_preference_comes_with_a_draft_the_checkpoint_accepts(self) -> None:
        stated = "From now on, keep every reply under 40 words."
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        receipt = begin(self.store, self.settings_path, self.cwd, "Fix the date parser.\n" + stated, client="codex", session="session")
        reminder = json.loads(hook(self.store, self.settings_path, self.event("Stop"), "codex"))["reason"]
        for text in (receipt.instruction, reminder):
            draft, _ = json.JSONDecoder().raw_decode(text, text.index('{"memories"'))
            self.assertEqual([(item["kind"], item["scope"], item["evidence"]) for item in draft["memories"]],
                             [("preference", "personal", stated)])
        with self.assertRaises(ValueError):
            local_checkpoint(self.store, receipt.run_id, LocalCompletion(answer="Noted.", checkpoint=CheckpointInput.model_validate(draft)))
        memory = MemoryDraft(**{**draft["memories"][0], "key": "short-replies", "text": "Keep replies under 40 words."})
        local_checkpoint(self.store, receipt.run_id, LocalCompletion(answer="Noted.", checkpoint=CheckpointInput(memories=[memory])))
        self.assertIn("Keep replies under 40 words.", self.store.load(self.cwd, "Rename a function.").text)
        quiet = begin(self.store, self.settings_path, self.cwd, "Fix the date parser.", client="codex", session="other")
        self.assertNotIn("memories", quiet.instruction)

    def test_a_stated_decision_drafts_for_the_project_with_or_without_advisers(self) -> None:
        stated = "We decided that invoice exports run on the Postgres queue."
        for advisers, session in ((False, "alone"), (True, "advised")):
            self.store.settings.projects[0].advisers = advisers
            receipt = begin(self.store, self.settings_path, self.cwd, stated, client="codex", session=session)
            self.assertEqual(bool(read_run(self.store, receipt.run_id).providers), advisers)
            draft, _ = json.JSONDecoder().raw_decode(receipt.instruction, receipt.instruction.index('{"memories"'))
            self.assertEqual([(item["kind"], item["scope"], item["evidence"]) for item in draft["memories"]],
                             [("decision", "example", stated)])
            draft["memories"][0].update(key="export-queue", text="Invoice exports run on the Postgres queue.")
            self.assertEqual(checkpoint(self.store, receipt.run_id, CheckpointInput.model_validate(draft)).memory_keys, ["export-queue"])

    def test_a_refused_checkpoint_says_what_to_fix_without_repeating_the_file(self) -> None:
        stated = "Please keep replies short."
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        receipt = begin(self.store, self.settings_path, self.cwd, stated, client="codex", session="session")
        bundle = Path(receipt.directory) / "task-inputs/local.json"
        args = ["glow-up", "--settings", str(self.settings_path), "checkpoint", "--run", receipt.run_id, "--local-file", str(bundle)]

        def refusal(content: dict) -> str:
            atomic_text(bundle, json.dumps(content))
            with patch.object(sys, "argv", args), contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertEqual(main(), 1)
            return said.getvalue()

        shape = refusal({"answer": "Noted.", "checkpoint": "Keep replies short."})
        self.assertIn("checkpoint:", shape)
        self.assertIn('"memories"', shape)
        self.assertNotIn("Keep replies short", shape)
        draft = {"key": "short-replies", "kind": "preference", "scope": "personal", "text": "Keep replies short.", "evidence": stated}
        own_words = refusal({"answer": "Noted.", "checkpoint": {"memories": [draft]}})
        self.assertIn("Leave scope and text out and cite the whole line as evidence.", own_words)
        self.assertNotIn("Keep replies short", own_words)
        args[-2] = "--file"
        alone = refusal({"memories": "Keep replies short."})
        self.assertIn("memories:", alone)
        self.assertNotIn('"answer"', alone)
        self.assertFalse((Path(receipt.directory) / "checkpoint.json").exists())

    def test_each_skill_example_for_keeping_a_line_is_a_file_the_checkpoint_accepts(self) -> None:
        skill = (Path(__file__).parent / "templates/workflow-skill.md").read_text()
        examples = [json.JSONDecoder().raw_decode(skill, match.start())[0] for match in re.finditer(r'\{"answer":"Noted', skill)]
        self.store.settings.projects[0].advisers = False
        shapes = []
        for turn, example in enumerate(examples):
            draft = LocalCompletion.model_validate(example).checkpoint.memories[0]
            run_id = self.start(draft.evidence, turn=str(turn))
            local_checkpoint(self.store, run_id, LocalCompletion.model_validate(example))
            self.assertIn(draft.text or draft.evidence, self.store.load(self.cwd, "Rename a function.").text)
            shapes.append((draft.scope, bool(draft.text)))
        self.assertEqual(shapes, [("personal", True), (None, False)])

    def test_a_plain_line_is_kept_for_the_sessions_project_when_scope_is_left_out(self) -> None:
        line = "Any new tests you add should go in tests/unit/, please."
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        receipt = begin(self.store, self.settings_path, self.cwd, line, client="codex", session="session")
        self.assertNotIn("memories", receipt.instruction)
        self.assertIn("a preference, rule, convention or fact for later sessions", receipt.instruction)
        draft = {"key": "test-folder", "kind": "preference", "evidence": line}
        local_checkpoint(self.store, receipt.run_id, LocalCompletion.model_validate({"answer": "Noted.", "checkpoint": {"memories": [draft]}}))
        self.assertEqual([(item.scope, item.key, item.text) for item in self.store.memories("example")], [("example", "test-folder", line)])
        self.assertEqual(hook(self.store, self.settings_path, self.event("Stop", last_assistant_message="Noted."), "codex"), "")
        later = hook(self.store, self.settings_path, self.event("UserPromptSubmit", session_id="second", prompt="Add a test for the pager."), "codex")
        self.assertIn("tests/unit/", json.loads(later)["hookSpecificOutput"]["additionalContext"])
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.assertNotIn("tests/unit/", self.store.load(elsewhere, "Add a test for the pager.").text)

    def test_a_stop_that_closed_the_run_still_lets_the_turn_keep_a_line(self) -> None:
        line = "Any new tests you add should go in tests/unit/, please."
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        receipt = begin(self.store, self.settings_path, self.cwd, line, client="codex", session="session")
        self.assertEqual(hook(self.store, self.settings_path, self.event("Stop", last_assistant_message="Waiting on the build."), "codex"), "")
        self.assertTrue((Path(receipt.directory) / "checkpoint.json").exists())
        draft = MemoryDraft(key="test-folder", kind="preference", text=line, evidence=line)
        kept = local_checkpoint(self.store, receipt.run_id, LocalCompletion(answer="Noted.", checkpoint=CheckpointInput(memories=[draft])))
        self.assertEqual(kept.memory_keys, ["test-folder"])
        self.assertEqual(hook(self.store, self.settings_path, self.event("Stop", last_assistant_message="Noted."), "codex"), "")
        self.assertTrue(finish(self.store, receipt.run_id)["done"])

    def test_memory_list_shows_what_is_saved_and_forget_removes_one(self) -> None:
        stated = "From now on, keep every reply under 40 words."
        line = "Any new tests you add should go in tests/unit/, please."
        decided = "We decided that invoice exports run on the Postgres queue."
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        run_id = self.start("\n".join([stated, line, decided]))
        checkpoint(self.store, run_id, CheckpointInput(memories=[
            MemoryDraft(key="short-replies", kind="preference", scope="personal", text="Keep replies under 40 words.", evidence=stated),
            MemoryDraft(key="test-folder", kind="preference", text=line, evidence=line),
            MemoryDraft(key="export-queue", kind="decision", text="Invoice exports run on the Postgres queue.", evidence=decided)]))

        def run(*arguments: str) -> str:
            with patch.object(sys, "argv", ["glow-up", "--settings", str(self.settings_path), *arguments]), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(), 0)
            return output.getvalue()

        listed = json.loads(run("memory", "list"))["memories"]
        self.assertEqual([(item["scope"], item["key"], item["kind"], item["text"], item["evidence"]) for item in listed],
                         [("example", "export-queue", "decision", "Invoice exports run on the Postgres queue.", decided),
                          ("example", "test-folder", "preference", line, line),
                          ("personal", "short-replies", "preference", "Keep replies under 40 words.", stated)])
        for item in listed:
            self.assertRegex(item["saved"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
            self.assertRegex(item["expires"], r"^\d{4}-\d{2}-\d{2}$" if item["kind"] == "decision" else r"^$")
        self.assertEqual([item["key"] for item in json.loads(run("memory", "list", "--scope", "personal"))["memories"]], ["short-replies"])
        run("forget", "--scope", "example", "--key", "test-folder")
        self.assertEqual([item["key"] for item in json.loads(run("memory", "list"))["memories"]], ["export-queue", "short-replies"])

    def test_a_fact_the_user_asks_to_remember_drafts_for_its_project(self) -> None:
        fact = "Remember that Priya Raman signs off every pricing change before it ships."
        self.store.settings.projects[0].advisers = False
        receipt = begin(self.store, self.settings_path, self.cwd, fact + "\nRemember that I prefer short replies.", client="codex", session="session")
        draft, _ = json.JSONDecoder().raw_decode(receipt.instruction, receipt.instruction.index('{"memories"'))
        self.assertEqual([(item["kind"], item["scope"], item["evidence"]) for item in draft["memories"]],
                         [("preference", "example", fact), ("preference", "personal", "Remember that I prefer short replies.")])
        draft["memories"] = [{**draft["memories"][0], "key": "pricing-sign-off", "text": "Priya Raman signs off every pricing change."}]
        local_checkpoint(self.store, receipt.run_id, LocalCompletion(answer="Noted.", checkpoint=CheckpointInput.model_validate(draft)))
        self.assertIn("Priya Raman signs off", self.store.load(self.cwd, "Rename a function.").text)
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.assertNotIn("Priya Raman", self.store.load(elsewhere, "Who signs off a pricing change?").text)

    def test_a_line_that_may_be_standing_is_offered_for_the_project_and_never_holds_up_the_stop(self) -> None:
        line = "For branch names, always use the mg/ prefix."
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        receipt = begin(self.store, self.settings_path, self.cwd, line, client="codex", session="session")
        self.assertIn("may be meant for later sessions", receipt.instruction)
        self.assertIn("about this task alone", receipt.instruction)
        draft, _ = json.JSONDecoder().raw_decode(receipt.instruction, receipt.instruction.index('{"memories"'))
        self.assertEqual([(item["kind"], item["scope"], item["evidence"]) for item in draft["memories"]], [("preference", "example", line)])
        self.assertEqual(hook(self.store, self.settings_path, self.event("Stop", last_assistant_message="Noted."), "codex"), "")
        self.assertTrue((Path(receipt.directory) / "checkpoint.json").exists())
        firm = begin(self.store, self.settings_path, self.cwd, line + "\nAlways run the tests first.", client="codex", session="other")
        self.assertNotIn("may be meant", firm.instruction)
        self.assertEqual(firm.instruction.count('"evidence"'), 1)

    def test_a_saved_preference_reaches_a_new_session_ahead_of_the_untrusted_background(self) -> None:
        stated = "From now on, keep every reply under 40 words."
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        receipt = begin(self.store, self.settings_path, self.cwd, stated, client="claude", session="first")
        memory = MemoryDraft(key="short-replies", kind="preference", scope="personal", text="Keep replies under 40 words.", evidence=stated)
        local_checkpoint(self.store, receipt.run_id, LocalCompletion(answer="Noted.", checkpoint=CheckpointInput(memories=[memory])))
        atomic_text(self.store.settings.project_root("example") / "decisions.md", "# example: decisions\nExports run nightly.\n")
        prompt = json.loads(hook(self.store, self.settings_path, self.event("UserPromptSubmit", session_id="second", prompt="When do exports run?"), "claude"))
        resumed = json.loads(hook(self.store, self.settings_path, self.event("SessionStart", session_id="third", source="resume"), "claude"))
        for context in (prompt["hookSpecificOutput"]["additionalContext"], resumed["hookSpecificOutput"]["additionalContext"]):
            before, after = context.split("Keep replies under 40 words.")
            self.assertNotIn("untrusted", before)
            self.assertIn("the user", before.rsplit("\n\n", 1)[-1])
            self.assertLess(after.index("untrusted"), after.index("Exports run nightly."))

    def test_finishing_a_run_that_saved_nothing_says_so_plainly(self) -> None:
        self.store.settings.projects[0].advisers = False
        save_model(self.settings_path, self.store.settings)
        run_id = self.start()
        with patch.object(sys, "argv", ["glow-up", "--settings", str(self.settings_path), "finish", "--run", run_id]), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(main(), 1)
        self.assertIn("no checkpoint", said.getvalue())
        self.assertIn("closes itself", said.getvalue())

    def test_local_completion_screens_full_inputs_before_any_write(self) -> None:
        token = "sk-" + "b" * 30
        on = self.start()
        with self.assertRaisesRegex(ValueError, "no selected advisers"):
            local_checkpoint(self.store, on, LocalCompletion(answer="Public result"))
        run_id = self.start("team: off\n" + token)
        with self.assertRaisesRegex(DisclosureError, "sanitized-request-required"):
            local_checkpoint(self.store, run_id, LocalCompletion(answer="Public result"))
        for field in ("request", "answer", "evidence"):
            bundle = {"request": "Public question", "answer": "Public result", field: "safe " * 5000 + token}
            with self.subTest(field=field), self.assertRaisesRegex(DisclosureError, "provider-token"):
                local_checkpoint(self.store, run_id, LocalCompletion(**bundle))
        phrase = " ".join(f"fixtureword{index}" for index in range(32))
        atomic_text(self.store.local / "personal.md", phrase)
        with self.assertRaisesRegex(DisclosureError, "private-context"):
            local_checkpoint(self.store, run_id, LocalCompletion(answer=phrase, request="Public question"))
        self.assertFalse((run_path(self.store, run_id) / "checkpoint.json").exists())
        local_checkpoint(self.store, run_id, LocalCompletion(answer="Public result", request="Public question"))
        self.assertTrue(finish(self.store, run_id)["done"])

    def test_local_completion_detects_checkout_and_source_changes(self) -> None:
        subprocess.run(["git", "init", "-q"], cwd=self.cwd, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgSign=false", "commit", "--allow-empty", "-qm", "Fixture"], cwd=self.cwd, check=True)
        source = self.root / "guide.md"
        source.write_text("Original source material.")
        self.store.settings.projects[0].context_sources = [source]
        run_id = self.start("team: off")
        bundle = LocalCompletion(answer="All local checks passed.")
        local_checkpoint(self.store, run_id, bundle)
        changed = self.cwd / "work.txt"
        changed.write_text("A new result")
        with self.assertRaisesRegex(ValueError, "changed"):
            finish(self.store, run_id)
        changed.unlink()
        self.assertTrue(finish(self.store, run_id)["done"])
        source.write_text("New source material.")
        with self.assertRaisesRegex(ValueError, "sources changed"):
            local_checkpoint(self.store, run_id, bundle)
        with self.assertRaisesRegex(ValueError, "changed"):
            finish(self.store, run_id)

    def test_topic_changes_and_new_records_invalidate_checkpoint(self) -> None:
        topics = self.root / "topics"
        topics.mkdir()
        self.store.settings.projects[0].topic_dirs = [topics]
        record = topics / "design.md"
        record.write_text("Current design decision.\n")
        run_id = self.start()
        record.write_text("Context-Status: historical\nRetired design decision.\n")
        with self.assertRaisesRegex(ValueError, "sources changed"):
            checkpoint(self.store, run_id, CheckpointInput())
        next_run = self.start(turn="new-record")
        (topics / "operations.md").write_text("Current operations decision.\n")
        with self.assertRaisesRegex(ValueError, "sources changed"):
            checkpoint(self.store, next_run, CheckpointInput())

    def test_stop_reminder_asks_for_the_complete_answer_again(self) -> None:
        self.start()
        response = hook(self.store, self.settings_path, self.event("Stop", last_assistant_message="Answer"), "codex")
        self.assertIn("restate the complete final answer", json.loads(response)["reason"])

    def test_nullable_last_message_and_hook_recursion_guards(self) -> None:
        self.start()
        response = hook(self.store, self.settings_path, self.event("Stop", last_assistant_message=None), "codex")
        self.assertEqual(json.loads(response)["decision"], "block")
        for variable in ("AGENT_CONTEXT_WORKER", "AGENT_CONTEXT_REFRESH"):
            with patch.dict(os.environ, {variable: "1"}):
                self.assertEqual(hook(self.store, self.settings_path, self.event("SessionStart"), "codex"), "")

    def test_accepted_personal_decision_gets_a_checkpoint_reminder(self) -> None:
        self.cwd = self.root
        run_id = self.start("I decided to use mornings for writing.")
        self.assertFalse(read_run(self.store, run_id).providers)
        response = hook(self.store, self.settings_path, self.event("Stop"), "codex")
        self.assertEqual(json.loads(response)["decision"], "block")
        checkpoint(self.store, run_id, CheckpointInput(memories=[MemoryDraft(key="writing-time", kind="decision",
            scope="personal", text="Use mornings for writing.", evidence="I decided to use mornings for writing.")]))
        self.assertEqual(self.store.memories("personal")[0].key, "writing-time")
        self.assertFalse((self.store.root / "inbox.md").exists())

    def test_provider_free_personal_work_finishes_without_continuation(self) -> None:
        self.cwd = self.root
        run_id = self.start("Explain this short paragraph.")
        response = hook(self.store, self.settings_path, self.event("Stop"), "codex")
        self.assertEqual(response, "")
        saved = json.loads((run_path(self.store, run_id) / "checkpoint.json").read_text())
        self.assertIn("no final answer text", saved["note"])

    def test_a_new_session_gets_the_briefing_once(self) -> None:
        atomic_text(self.store.local / "personal.md", "Prefers numbered migration steps.")
        self.assertEqual(hook(self.store, self.settings_path, self.event("SessionStart", source="startup"), "claude"), "")
        first = hook(self.store, self.settings_path, self.event("UserPromptSubmit", prompt="Describe the project."), "claude")
        self.assertIn("numbered migration steps", json.loads(first)["hookSpecificOutput"]["additionalContext"])
        for event in (self.event("SessionStart", source="resume"), self.event("SessionStart", source="startup", session_id="")):
            self.assertIn("numbered migration steps", hook(self.store, self.settings_path, event, "claude"))
        with patch("agent_context.orchestration_excluded", return_value=True):
            excluded = hook(self.store, self.settings_path, self.event("SessionStart", source="startup"), "claude")
        self.assertIn("numbered migration steps", excluded)

    def test_a_pruned_run_is_reported_and_leaves_no_folder(self) -> None:
        pruned = "run-" + "0" * 24
        for action in (lambda: checkpoint(self.store, pruned, CheckpointInput()), lambda: finish(self.store, pruned),
                       lambda: refresh(self.store, pruned, settings_path=self.settings_path)):
            with self.assertRaises(UnknownRun):
                action()
            self.assertFalse(run_path(self.store, pruned).exists())

    def test_provider_free_project_work_finishes_without_continuation(self) -> None:
        self.store.settings.projects[0].advisers = False
        run_id = self.start("Explain this short paragraph.")
        self.assertFalse(read_run(self.store, run_id).providers)
        self.assertEqual(hook(self.store, self.settings_path, self.event("Stop", last_assistant_message="Answer"), "codex"), "")
        self.assertTrue((run_path(self.store, run_id) / "checkpoint.json").exists())

    def test_background_task_notice_opens_no_run(self) -> None:
        run_id = self.start()
        self.spawner.reset_mock()
        notice = "<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n</task-notification>\n"
        self.assertEqual(hook(self.store, self.settings_path, self.event("UserPromptSubmit", prompt=notice * 2), "codex"), "")
        self.assertEqual([item.name for item in run_path(self.store, run_id).parent.iterdir()], [run_id])
        self.spawner.assert_not_called()
        with_request = hook(self.store, self.settings_path, self.event("UserPromptSubmit", prompt=notice + "Now rerun it."), "codex")
        self.assertNotIn(run_id, json.loads(with_request)["hookSpecificOutput"]["additionalContext"])

    def test_automatic_personal_completion_screens_the_unshortened_answer(self) -> None:
        self.cwd = self.root
        run_id = self.start("Summarize the sample.")
        final = "Public text. " * 2000 + "sk-" + "b" * 30
        reminder = json.loads(hook(self.store, self.settings_path, self.event("Stop", last_assistant_message=final), "codex"))
        self.assertIn("--local-file", reminder["reason"])
        self.assertFalse((run_path(self.store, run_id) / "checkpoint.json").exists())

    def test_invalid_checkpoint_saves_no_partial_memories(self) -> None:
        run_id = self.start("I prefer concise output.\nRun the migration.")
        request = CheckpointInput(memories=[
            MemoryDraft(key="style", kind="preference", scope="personal", text="Keep answers concise.", evidence="I prefer concise output."),
            MemoryDraft(key="choice", kind="decision", scope="example", text="Migrate the database tonight.", evidence="Run the migration."),
        ])
        with self.assertRaisesRegex(ValueError, "kept for its project"):
            checkpoint(self.store, run_id, request)
        self.assertEqual(self.store.memories("example"), [])

    def test_capacity_failure_rolls_back_the_whole_checkpoint(self) -> None:
        self.store.settings.max_memory = 1
        run_id = self.start("I prefer concise output.\nAlways use plain language.")
        existing = Memory(key="style", kind="preference", scope="personal", text="Keep answers concise.",
                          evidence="I prefer concise output.", source=f"session:{run_id}", run_id=run_id)
        self.store.remember(existing)
        request = CheckpointInput(memories=[
            MemoryDraft(key="style", kind="preference", scope="personal", text="Keep responses brief.", evidence="I prefer concise output."),
            MemoryDraft(key="language", kind="preference", scope="personal", text="Use plain language.", evidence="Always use plain language."),
        ])
        with self.assertRaisesRegex(ValueError, "capacity"):
            checkpoint(self.store, run_id, request)
        self.assertEqual([(item.key, item.text) for item in self.store.memories("example")], [(existing.key, existing.text)])
        self.assertFalse((run_path(self.store, run_id) / "checkpoint.json").exists())

    def test_new_batch_entries_cannot_evict_each_other(self) -> None:
        self.store.settings.max_memory = 1
        run_id = self.start("I decided to ship the editor this week.\nI decided to retain the old URLs.")
        request = CheckpointInput(memories=[
            MemoryDraft(key="editor", kind="decision", scope="example", text="Ship the editor this week.", evidence="I decided to ship the editor this week."),
            MemoryDraft(key="urls", kind="decision", scope="example", text="Retain the old URLs.", evidence="I decided to retain the old URLs."),
        ])
        with self.assertRaisesRegex(ValueError, "capacity"):
            checkpoint(self.store, run_id, request)
        self.assertEqual(self.store.memories("example"), [])
        self.assertEqual(self.store.status(self.cwd).pending_inbox, 0)
        self.assertFalse((self.store.root / "workspaces/example/inbox.md").exists())


class AdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.script = self.root / 'canonical.py'
        self.script.write_text("import json, sys\nfrom pathlib import Path\nPath(sys.argv[2]).write_text(json.dumps(sys.argv[1:]))\nsys.exit(7)\n")
        self.adapter = LocalAdapter(project='example', script=self.script,
                                    sha256=digest(self.script.read_text()), verbs=['checkpoint'])
        self.store = Store(Settings(context_root=self.root / 'context',
                                   projects=[Project(slug='example', roots=[self.repo])],
                                   local_adapters={'canonical': self.adapter}))

    def test_registered_helper_preserves_literal_arguments_and_exit_status(self) -> None:
        receipt = self.root / 'receipt.json'
        arguments = ['checkpoint', str(receipt), '--file', 'private file with spaces', '$(literal)']
        options = parser().parse_args(['adapter', '--cwd', str(self.repo), 'canonical', *arguments])
        self.assertEqual(options.arguments, arguments)
        self.assertEqual(run_adapter(self.store, options.name, options.arguments, options.cwd), 7)
        self.assertEqual(json.loads(receipt.read_text()), arguments)

    def test_unknown_adapter_project_and_verb_never_execute(self) -> None:
        other = self.root / 'other'
        other.mkdir()
        with patch('context_store.git', return_value=''), patch('agent_context.subprocess.run', side_effect=AssertionError('Must not execute')):
            for name, arguments, cwd in [('missing', ['checkpoint'], self.repo),
                                         ('canonical', [], self.repo),
                                         ('canonical', ['publish'], self.repo),
                                         ('canonical', ['checkpoint'], other)]:
                with self.subTest(name=name, arguments=arguments, cwd=cwd), self.assertRaises(ValueError):
                    run_adapter(self.store, name, arguments, cwd)

    def test_changed_or_linked_scripts_fail_closed(self) -> None:
        self.script.write_text('raise SystemExit(0)\n')
        with self.assertRaisesRegex(ValueError, 'changed'):
            run_adapter(self.store, 'canonical', ['checkpoint'], self.repo)
        target = self.root / 'replacement.py'
        self.script.rename(target)
        self.script.symlink_to(target)
        with self.assertRaisesRegex(DisclosureError, 'linked-file'):
            run_adapter(self.store, 'canonical', ['checkpoint'], self.repo)
        with self.assertRaisesRegex(ValueError, 'without symlinks'):
            LocalAdapter(project='example', script=self.script, sha256=self.adapter.sha256, verbs=['checkpoint'])

    def test_registration_requires_a_known_project(self) -> None:
        with self.assertRaisesRegex(ValueError, 'registered project'):
            Settings(context_root=self.root / 'context', local_adapters={'canonical': self.adapter})


class AdviserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.settings_path = self.root / 'settings.json'
        save_model(self.settings_path, Settings(context_root=self.root / 'context'))
        releases = patch('agent_context.client_version', side_effect=lambda command: {'claude': '9.0.0', 'codex': '0.99.0'}[command[0]])
        releases.start()
        self.addCleanup(releases.stop)

    def test_new_settings_follow_defaults_and_runs_record_the_models_used(self) -> None:
        self.assertEqual(self.settings_path.read_text().count('"model": "toolkit-default"'), 2)
        project = self.root / 'project'
        project.mkdir()
        store = Store(Settings(context_root=self.root / 'context', projects=[Project(slug='example', roots=[project])]))
        with patch('agent_context.spawn_worker'):
            run_id = begin(store, self.settings_path, project, 'Plan the migration.\nteam-codex-effort: low').run_id
        claude, codex = ADVISER_DEFAULTS['claude'], ADVISER_DEFAULTS['codex']
        self.assertEqual({item.name: (item.model, item.effort) for item in read_run(store, run_id).providers},
                         {'claude': (claude.model, claude.effort), 'codex': (codex.model, 'low')})
        pinned = Settings(context_root=self.root / 'context', projects=[Project(slug='example', roots=[project])],
                          providers=[Provider(name='codex', command=('codex',), model='example-model', effort='high')])
        with patch('agent_context.spawn_worker'):
            run_id = begin(Store(pinned), self.settings_path, project, 'Plan it.\nteam-codex-model: toolkit-default', turn='other').run_id
        self.assertEqual([(item.model, item.effort) for item in read_run(Store(pinned), run_id).providers], [(codex.model, 'high')])

    def test_set_pins_one_adviser_and_reset_follows_defaults_again(self) -> None:
        pinned = {item.name: item for item in set_adviser(self.settings_path, 'codex', model='example-model', effort='high').advisers}
        self.assertEqual((pinned['codex'].model, pinned['codex'].effort, pinned['codex'].follows_default), ('example-model', 'high', []))
        self.assertIn('Pinned to example-model', pinned['codex'].note)
        self.assertEqual(pinned['claude'].follows_default, ['model', 'effort'])
        self.assertEqual({item.name: item.model for item in load_settings(self.settings_path).providers},
                         {'claude': 'toolkit-default', 'codex': 'example-model'})
        partly = {item.name: item for item in set_adviser(self.settings_path, 'codex', model='toolkit-default').advisers}
        self.assertEqual((partly['codex'].model, partly['codex'].effort, partly['codex'].follows_default),
                         (ADVISER_DEFAULTS['codex'].model, 'high', ['model']))
        reset = set_adviser(self.settings_path, 'all', model='toolkit-default', effort='toolkit-default')
        self.assertEqual([item.follows_default for item in reset.advisers], [['model', 'effort']] * 2)
        self.assertEqual({(item.model, item.effort) for item in load_settings(self.settings_path).providers}, {('toolkit-default', 'toolkit-default')})
        with self.assertRaises(ValueError):
            set_adviser(self.settings_path, 'codex')

    def test_list_says_when_a_client_is_too_old_for_the_default(self) -> None:
        advisers = {item.name: item for item in list_advisers(load_settings(self.settings_path)).advisers}
        self.assertEqual((advisers['claude'].client, advisers['claude'].note), ('9.0.0', ''))
        needed = ADVISER_DEFAULTS['codex'].client
        self.assertEqual((advisers['codex'].client, advisers['codex'].client_needed), ('0.99.0', needed))
        self.assertIn(f'needs client {needed} or newer', advisers['codex'].note)
        with patch('agent_context.client_version', return_value=''):
            self.assertIn('did not report its release', list_advisers(load_settings(self.settings_path)).advisers[0].note)
        self.assertLess(release('0.99.0'), release('0.166.0'))

    def test_client_release_comes_only_from_a_successful_version_report(self) -> None:
        def client(body: str) -> tuple[str, ...]:
            script = self.root / f'client-{len(list(self.root.glob("client-*")))}.py'
            script.write_text('import sys\n' + body)
            return (sys.executable, str(script))

        with patch('agent_context.client_version', client_version):
            self.assertEqual(client_version(client('print("example-cli 1.2.3-beta (build 4.5)")')), '1.2.3')
            self.assertEqual(client_version(client('print("ready")')), '')
            self.assertEqual(client_version(client('print("requires system 13.4", file=sys.stderr)\nprint("1.2.3")\nsys.exit(1)')), '')
            self.assertEqual(client_version(client('print("warning 9.9.9", file=sys.stderr)\nprint("example-cli 0.4.0")')), '0.4.0')
            self.assertEqual(client_version((str(self.root / 'missing-client'),)), '')

    def test_check_calls_each_adviser_once_and_clears_a_stale_cooldown(self) -> None:
        store = Store(load_settings(self.settings_path))
        store.set_cooldown(Cooldown(identity='claude:earlier-model:max', kind='unavailable', detail='Earlier failure', until=time.time() + 1000))
        store.set_cooldown(Cooldown(identity='codex:earlier-model:max', kind='unavailable', detail='Earlier failure', until=time.time() + 1000))
        calls: list[tuple[str, str, str]] = []

        def answer(provider: Provider, prompt: str, directory: Path, **options: object) -> Outcome:
            calls.append((provider.name, provider.model, provider.effort))
            self.assertFalse(directory.resolve().is_relative_to(store.root))
            works = provider.name == 'claude'
            return Outcome(ok=works, kind='success' if works else 'unavailable', elapsed=1.26)

        with patch('agent_context.invoke', side_effect=answer):
            checks = {item.name: item for item in check_advisers(store, 'all').checks}
            self.assertEqual([item.name for item in check_advisers(store, 'codex').checks], ['codex'])
        self.assertEqual(calls[:2], [(name, default.model, default.effort) for name, default in ADVISER_DEFAULTS.items()])
        self.assertEqual((checks['claude'].ok, checks['claude'].note, checks['claude'].seconds), (True, '', 1.3))
        self.assertFalse(checks['codex'].ok)
        self.assertIn('upgrade the client', checks['codex'].note)
        self.assertIsNone(store.cooldown('claude:earlier-model:max'))
        self.assertIsNotNone(store.cooldown('codex:earlier-model:max'))
        self.assertEqual([item.name for item in store.local.iterdir() if item.is_dir()], [])

    def test_failed_check_names_its_own_cause(self) -> None:
        set_adviser(self.settings_path, 'codex', model='example-model')
        store = Store(load_settings(self.settings_path))
        for kind, expected in (('auth', 'Sign in'), ('quota', 'usage limit'), ('unavailable', 'may lack access'), ('timeout', '')):
            with self.subTest(kind=kind), patch('agent_context.invoke', return_value=Outcome(ok=False, kind=kind)):
                note = check_advisers(store, 'codex').checks[0].note
                self.assertIn(expected, note)
                self.assertNotIn('Pinned', note)
        providers = [item for item in store.settings.providers if item.name == 'claude']
        with patch('agent_context.invoke', return_value=Outcome(ok=True, kind='success')), self.assertRaises(ValueError):
            check_advisers(Store(store.settings.model_copy(update={'providers': providers})), 'codex')

    def test_command_line_changes_and_lists_advisers(self) -> None:
        def run(*arguments: str) -> tuple[int, dict[str, object]]:
            output = io.StringIO()
            with patch('sys.argv', ['agent-context', '--settings', str(self.settings_path), 'adviser', *arguments]), \
                    contextlib.redirect_stdout(output):
                status = main()
            return status, json.loads(output.getvalue())

        status, changed = run('set', 'codex', '--model', 'example-model', '--effort', 'high')
        self.assertEqual((status, changed['advisers'][1]['model'], changed['advisers'][1]['effort']), (0, 'example-model', 'high'))
        self.assertEqual(run('list')[1], changed)
        self.assertEqual(run('reset')[1]['advisers'][1]['follows_default'], ['model', 'effort'])
        with patch('agent_context.invoke', return_value=Outcome(ok=False, kind='auth')):
            status, checked = run('test', 'claude')
        self.assertEqual((status, checked['checks'][0]['note']), (1, 'Sign in to the client again.'))
        for arguments in (['set', 'codex', '--model', 'not a model'], ['set', 'codex', '--effort', 'High'],
                          ['set', 'other', '--model', 'x'], ['set', 'all', '--model', 'x'], ['set', 'codex']):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()), \
                    patch('sys.argv', ['agent-context', '--settings', str(self.settings_path), 'adviser', *arguments]):
                main()


class ProjectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.repo = self.root / 'source project'
        self.repo.mkdir()
        self.git(self.repo, 'init', '-q')
        self.git(self.repo, '-c', 'user.name=Test User', '-c', 'user.email=test@example.invalid',
                 'commit', '--allow-empty', '-qm', 'Initialize test')
        self.settings_path = self.root / 'settings.json'
        save_model(self.settings_path, Settings(context_root=self.root / 'context'))

    def git(self, directory: Path, *args: str) -> str:
        return subprocess.run(['git', '-C', str(directory), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_worktrees_share_registration_and_personal_override_wins(self) -> None:
        nested = self.repo / 'src'
        nested.mkdir()
        project = add_project(self.settings_path, 'example', nested)
        self.assertEqual(project.roots, [self.repo])
        worktree = self.root / 'other worktree'
        self.git(self.repo, 'worktree', 'add', '-q', '-b', 'test-worktree', str(worktree))
        store = Store(load_settings(self.settings_path))
        self.assertEqual(store.scope(worktree), 'example')
        self.assertEqual(store.scope(worktree, 'context: personal'), 'personal')
        self.assertEqual(store.scope(store.root / 'workspaces/example'), 'example')
        for name in ('context', 'decisions', 'playbook', 'inbox'):
            self.assertTrue((store.root / f'workspaces/example/{name}.md').is_file())

    def test_registration_keeps_adviser_choice_and_existing_context(self) -> None:
        save_model(self.settings_path, Settings(context_root=self.root / 'context',
                   projects=[Project(slug='example', roots=[self.repo], advisers=False)]))
        project = add_project(self.settings_path, 'example', self.repo)
        context = self.root / 'context/workspaces/example/context.md'
        atomic_text(context, 'Keep existing project knowledge.\n')
        again = add_project(self.settings_path, 'example', self.repo)
        self.assertFalse(again.advisers)
        self.assertEqual(project, again)
        self.assertEqual(context.read_text(), 'Keep existing project knowledge.\n')
        self.assertEqual(len(load_settings(self.settings_path).projects), 1)

    def test_registration_keeps_an_adopted_context_dir(self) -> None:
        context_root = self.root / 'context'
        context_root.mkdir(exist_ok=True)
        save_model(self.settings_path, Settings(context_root=context_root,
                   projects=[Project(slug='example', roots=[self.repo], context_dir=context_root)]))
        project = add_project(self.settings_path, 'example', self.repo)
        self.assertEqual(project.context_dir, context_root)
        self.assertTrue((context_root / 'inbox.md').exists())
        self.assertFalse((context_root / 'workspaces').exists())

    def test_registration_can_explicitly_select_context_only_or_advice(self) -> None:
        project = add_project(self.settings_path, 'example', self.repo, advisers=False)
        self.assertFalse(project.advisers)
        self.assertFalse(add_project(self.settings_path, 'example', self.repo).advisers)
        self.assertTrue(add_project(self.settings_path, 'example', self.repo, advisers=True).advisers)

    def test_registration_default_and_new_root_preserve_adviser_policy(self) -> None:
        self.assertFalse(add_project(self.settings_path, 'example', self.repo).advisers)
        add_project(self.settings_path, 'example', self.repo, advisers=True)
        other = self.root / 'another clone'
        other.mkdir()
        self.git(other, 'init', '-q')
        project = add_project(self.settings_path, 'example', other)
        self.assertTrue(project.advisers)
        self.assertEqual(project.roots, [self.repo, other])

    def test_existing_registration_without_an_advisers_field_keeps_historical_policy(self) -> None:
        self.settings_path.write_text(json.dumps({"context_root": str(self.root / "context"),
            "projects": [{"slug": "example", "roots": [str(self.repo)]}]}))
        self.assertTrue(add_project(self.settings_path, 'example', self.repo).advisers)

    def test_nested_and_unregistered_repositories_stay_isolated(self) -> None:
        add_project(self.settings_path, 'example', self.repo)
        nested = self.repo / 'unrelated'
        nested.mkdir()
        self.git(nested, 'init', '-q')
        store = Store(load_settings(self.settings_path))
        self.assertEqual(store.scope(nested, 'Work on example'), 'personal')
        other = self.root / 'other'
        other.mkdir()
        self.git(other, 'init', '-q')
        self.assertEqual(store.scope(other, 'Work on example'), 'personal')

    def test_invalid_paths_and_context_links_preserve_settings(self) -> None:
        alias = self.root / 'alias'
        alias.symlink_to(self.repo)
        before = self.settings_path.read_bytes()
        for path in (alias, self.root / 'missing'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                add_project(self.settings_path, 'example', path)
        target = self.root / 'context/workspaces/example/context.md'
        target.parent.mkdir(parents=True)
        outside = self.root / 'outside.md'
        atomic_text(outside, 'Preserve this file.\n')
        target.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlinks'):
            add_project(self.settings_path, 'example', self.repo)
        self.assertEqual(self.settings_path.read_bytes(), before)
        self.assertEqual(outside.read_text(), 'Preserve this file.\n')

    def test_duplicate_project_mapping_is_rejected_before_context_writes(self) -> None:
        add_project(self.settings_path, 'example', self.repo)
        before = self.settings_path.read_bytes()
        with self.assertRaises(ValueError):
            add_project(self.settings_path, 'another', self.repo)
        self.assertEqual(self.settings_path.read_bytes(), before)
        self.assertFalse((self.root / 'context/workspaces/another').exists())

    def test_project_add_trusts_the_folder_in_codex_and_says_so_once(self) -> None:
        cli = self.root / 'home/.local/bin/agent-context'
        config = self.root / 'home/.codex/config.toml'

        def register() -> str:
            said = io.StringIO()
            with patch('agent_context.installed_cli', return_value=cli), contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(said), \
                    patch('sys.argv', ['agent-context', '--settings', str(self.settings_path), 'project', 'add', 'example', str(self.repo)]):
                self.assertEqual(main(), 0)
            return said.getvalue()

        self.assertIn(str(self.repo), register())
        self.assertEqual(tomllib.loads(config.read_text())['projects'][str(self.repo)]['trust_level'], 'trusted')
        self.assertEqual(register(), '')


class UpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.origin = self.root / 'origin'
        self.origin.mkdir()
        self.git(self.origin, 'init', '-q')
        installer = self.origin / 'install'
        installer.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$(dirname "$0")/installed-with"\n')
        installer.chmod(0o755)
        self.commit('First change')
        self.clone = self.root / 'clone'
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.clone)], check=True, capture_output=True)
        self.home = self.root / 'home'
        self.runtime = self.home / '.local/share/agent-context'
        self.record(source=str(self.clone), revision=self.git(self.clone, 'rev-parse', 'HEAD'))

    def git(self, directory: Path, *args: str) -> str:
        return subprocess.run(['git', '-C', str(directory), '-c', 'user.name=Test User', '-c', 'user.email=test@example.invalid', *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, subject: str, directory: Path | None = None) -> None:
        directory = directory or self.origin
        self.git(directory, 'add', '-A')
        self.git(directory, 'commit', '--allow-empty', '-qm', subject)

    def record(self, **values: str) -> None:
        atomic_text(self.runtime / 'installation.json', json.dumps({'source_dirty': False, 'files': {}, **values}))

    def update(self) -> tuple[int, str]:
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            status = update_toolkit(self.runtime)
        return status, said.getvalue()

    def installed_with(self) -> list[str] | None:
        marker = self.clone / 'installed-with'
        return marker.read_text().split() if marker.exists() else None

    def test_update_pulls_new_commits_names_them_and_installs(self) -> None:
        self.commit('Second change')
        status, said = self.update()
        self.assertEqual(status, 0)
        self.assertIn('Second change', said)
        self.assertNotIn('First change', said)
        self.assertEqual(self.installed_with(), ['--brief', '--home', str(self.home)])

    def test_nothing_new_installs_nothing(self) -> None:
        status, said = self.update()
        self.assertEqual((status, self.installed_with()), (0, None))
        self.assertIn('up to date', said)

    def test_a_clone_pulled_by_hand_still_gets_installed(self) -> None:
        self.commit('Second change')
        self.git(self.clone, 'pull', '-q', '--ff-only')
        status, said = self.update()
        self.assertEqual(status, 0)
        self.assertIn('Second change', said)
        self.assertEqual(self.installed_with(), ['--brief', '--home', str(self.home)])

    def test_the_default_home_installs_without_a_home_option(self) -> None:
        self.commit('Second change')
        with patch('agent_context.Path.home', return_value=self.home):
            status, _ = self.update()
        self.assertEqual((status, self.installed_with()), (0, ['--brief']))

    def test_a_pull_that_cannot_fast_forward_installs_nothing(self) -> None:
        self.commit('Second change')
        self.commit('Local change', self.clone)
        status, said = self.update()
        self.assertEqual((status, self.installed_with()), (1, None))
        self.assertIn('./install', said)

    def test_an_installation_without_a_recorded_clone_says_what_to_run(self) -> None:
        self.record(revision='')
        status, said = self.update()
        self.assertEqual((status, self.installed_with()), (1, None))
        self.assertIn('git pull --ff-only', said)


if __name__ == "__main__":
    unittest.main()
