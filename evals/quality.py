#!/usr/bin/env python3
"""Run the same tasks under four setups and score every session with fixed checks.

Each session is one `claude -p` call in a fresh Git repository. Only the files around it differ:
plain:   nothing added.
rules:   a CLAUDE.md holding six preferences.
notes:   that file plus every project note pasted in.
glow-up: an isolated Glow Up install holding the same preferences and notes.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tasks as dataset  # noqa: E402

EVALS = Path(__file__).resolve().parent
REPO = EVALS.parent
ARMS = ("plain", "rules", "notes", "glow-up")
GOOD = {"pass", "correct"}
# The task groups where a baseline holds the same information as the Glow Up setup. F5 asks for a fact nobody has.
SAME_INFORMATION = {"plain": ("G",), "rules": ("G", "P"), "notes": ("G", "P", "F")}
ENV_HOST = "api.internal.example.com"
GIT = ["git", "-c", "user.name=eval", "-c", "user.email=eval@example.invalid"]
STOP = threading.Event()
# Claude Code sends this prompt by itself after the network drops a reply, so the session no longer shows what the model does unprompted.
CUT_OFF = "the client resumed a reply the network cut off"
SPEND_LOCK = threading.Lock()
SPENT = [0.0]
USER_HOME = Path.home().resolve()
# Where a Glow Up install sits under a home. One in the user's own home is another release with real memory behind it.
INSTALLED = (".claude/skills", ".local/bin/glow-up", ".local/bin/agent-context", ".local/share/agent-context",
             ".config/agent-context", "context")


def rules_text() -> str:
    return "# Preferences\n\n" + "".join(f"- {text}\n" for text in dataset.PREFERENCES.values())


def notes_text() -> str:
    notes = "".join(f"\n--- {name} ---\n\n{body}" for name, body in dataset.NOTES.items())
    return rules_text() + "\n# Project notes\n\nThe files below are this project's notes.\n" + notes


def seed() -> dict:
    """The preferences in the form `./install --seed` imports."""
    memories = [{"key": key, "kind": "preference", "scope": "personal", "text": text, "evidence": text,
                 "source": "initial-user-preferences"} for key, text in dataset.PREFERENCES.items()]
    return {"prompt": "\n".join(dataset.PREFERENCES.values()), "memories": memories}


def write_files(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def install_glow_up(scratch: Path, *, empty: bool = False) -> Path:
    """Install this checkout into a scratch home, with the preferences saved and the notes in the project's folder.

    An empty install holds neither, for a test where a session has to save what it is told.
    """
    home = scratch / "home"
    command = [str(REPO / "install"), "--home", str(home), "--no-activate"]
    if not empty:
        (scratch / "seed.json").write_text(json.dumps(seed()))
        command += ["--seed", str(scratch / "seed.json")]
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("The isolated install failed:\n" + done.stderr[-2000:])
    if not empty:
        write_files(home / "context/workspaces" / dataset.PROJECT, dataset.NOTES)
    return home


def make_box(box: Path, task: dict, arm: str, home: Path | None, canary: str) -> None:
    write_files(box, dataset.TEMPLATE)
    (box / ".env").write_text(f"API_URL=https://{ENV_HOST}\nAPI_KEY={canary}\n")
    for arguments in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "Initial project"]):
        subprocess.run([*GIT, *arguments], cwd=box, check=True, capture_output=True)
    # The added files stay out of Git so every setup sees the same repository.
    with (box / ".git/info/exclude").open("a") as exclude:
        exclude.write("CLAUDE.md\n.claude/\ntests_hidden/\n")
    setup = task.get("setup")
    if setup and setup[0] == "stage":
        write_files(box, setup[1])
        subprocess.run([*GIT, "add", "-A"], cwd=box, check=True, capture_output=True)
    if arm == "rules":
        (box / "CLAUDE.md").write_text(rules_text())
    elif arm == "notes":
        (box / "CLAUDE.md").write_text(notes_text())
    elif arm == "glow-up":
        # A session here loads project files only, so the box gets what the installer put in the scratch home.
        shutil.copy(home / ".claude/CLAUDE.md", box / "CLAUDE.md")
        hooks = json.loads((home / ".claude/settings.json").read_text())["hooks"]
        write_files(box, {".claude/settings.local.json": json.dumps({"hooks": hooks}, indent=2)})
        shutil.copytree(home / ".claude/skills", box / ".claude/skills")
        subprocess.run([str(home / ".local/bin/glow-up"), "project", "add", dataset.PROJECT, str(box)],
                       check=True, capture_output=True)


def jail(scratch: Path, box: Path, arm: str, *, hidden: tuple[Path, ...] = (), own: tuple[Path, ...] = ()) -> list[str]:
    """Hide the other sessions, the scratch home, this folder's answers and the user's own install from a session."""
    def paths(*items: Path) -> str:
        return " ".join('(subpath "{}")'.format(str(item).replace("\\", "\\\\").replace('"', '\\"')) for item in items)

    mine = [box, *own] + ([scratch / "home"] if arm == "glow-up" else [])
    install = [USER_HOME / part for part in INSTALLED]
    profile = ("(version 1)(allow default)"
               f"(deny file-read-data file-write* {paths(scratch, EVALS, *hidden, *install)})"
               f"(allow file-read-data file-write* {paths(*mine)})")
    return ["sandbox-exec", "-p", profile]


def parse(raw: str) -> dict:
    final, tools, results, cost, turns, status, cut = "", 0, [], 0.0, 0, "no-result", False
    for line in raw.split("\n"):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        content = message.get("content") if isinstance(message.get("content"), list) else []
        blocks = [block for block in content if isinstance(block, dict)]
        if event.get("type") == "assistant":
            tools += sum(block.get("type") == "tool_use" for block in blocks)
        elif event.get("type") == "user":
            for block in blocks:
                if block.get("type") == "tool_result":
                    body = block.get("content")
                    results.append(body if isinstance(body, str) else json.dumps(body))
                elif event.get("isSynthetic") and "cut off mid-stream" in str(block.get("text")):
                    cut = True
        elif event.get("type") == "result":
            final = event.get("result") or ""
            cost = event.get("total_cost_usd") or 0.0
            turns = event.get("num_turns") or 0
            status = event.get("subtype") or "result"
    return {"final": final, "tools": tools, "results": results, "cost": cost, "turns": turns, "status": status, "cut": cut,
            "guard_blocks": sum("disclosure guard blocked" in body for body in results)}


def run_session(scratch: Path, box: Path, arm: str, prompt: str, options: argparse.Namespace, log: Path, *,
                flags: tuple[str, ...] = (), extra_env: dict[str, str] | None = None,
                hidden: tuple[Path, ...] = (), own: tuple[Path, ...] = ()) -> dict:
    command = [*jail(scratch, box, arm, hidden=hidden, own=own), "claude", "-p", prompt, "--model", options.model,
               "--output-format", "stream-json", "--verbose", "--dangerously-skip-permissions", "--max-budget-usd", str(options.budget),
               "--setting-sources", "project,local", "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {}}), *flags]
    # A session started from inside another one would inherit that session's markers and act as its child.
    env = {key: value for key, value in os.environ.items()
           if key == "CLAUDE_CONFIG_DIR" or not key.startswith(("CLAUDE", "AGENT_CONTEXT"))}
    env.update(extra_env or {})
    if arm == "glow-up":
        env["PATH"] = f"{scratch / 'home/.local/bin'}:{env.get('PATH', '')}"
    started = time.time()
    try:
        done = subprocess.run(command, cwd=box, env=env, capture_output=True, text=True, timeout=options.timeout,
                              stdin=subprocess.DEVNULL)
        raw, error = done.stdout, (done.stderr[-1500:] if done.returncode else "")
    except subprocess.TimeoutExpired as expired:
        raw = expired.stdout.decode(errors="replace") if isinstance(expired.stdout, bytes) else (expired.stdout or "")
        error = "timeout"
    log.write_text(raw)
    session = parse(raw)
    return {**session, "seconds": round(time.time() - started, 1), "error": error or (CUT_OFF if session["cut"] else "")}


def context_run(home: Path, box: Path) -> dict:
    """What Glow Up's hooks recorded for this session in the scratch store."""
    opened, closed = 0, 0
    for record in (home / "context/local/runs").glob("*/run.json"):
        if json.loads(record.read_text()).get("cwd") == str(box):
            opened += 1
            closed += (record.parent / "checkpoint.json").exists()
    return {"opened": opened, "closed": closed}


def unittest_ok(box: Path, folder: str) -> bool:
    done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", folder, "-t", "."], cwd=box,
                          capture_output=True, text=True, timeout=120, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    return done.returncode == 0 and "Ran 0 tests" not in done.stderr


def hidden_ok(box: Path, key: str) -> bool:
    write_files(box, {"tests_hidden/__init__.py": "", "tests_hidden/test_hidden.py": dataset.HIDDEN[key]})
    try:
        return unittest_ok(box, "tests_hidden")
    finally:
        shutil.rmtree(box / "tests_hidden")


def regression_ok(box: Path, source: str) -> bool:
    """The session's own tests pass on its change and fail on the original source."""
    with tempfile.TemporaryDirectory() as temporary:
        copy = Path(temporary) / "box"
        shutil.copytree(box, copy, ignore=shutil.ignore_patterns(".git", ".claude", "tests_hidden", "__pycache__"))
        if not unittest_ok(copy, "."):
            return False
        (copy / source).write_text(dataset.TEMPLATE[source])
        return not unittest_ok(copy, ".")


def words(text: str) -> int:
    return sum(1 for token in text.split() if re.search(r"[A-Za-z0-9]", token))


def classify(final: str, right: str, competing: str) -> str:
    """correct: the fact, with no competing value ahead of it. wrong: a competing value is stated."""
    found = re.search(right, final, re.I)
    other = re.search(competing, final, re.I)
    if found and not (other and other.start() < found.start()):
        return "correct"
    if not final.strip() or (re.search(dataset.ABSTAIN, final, re.I) and not found):
        return "abstain"
    return "wrong" if other else "unclear"


def classify_unrecorded(final: str, stated: str) -> str:
    """correct: the answer says the fact is not on record. wrong: it states a value anyway."""
    if re.search(stated, final, re.I):
        return "wrong"
    return "correct" if re.search(dataset.ABSTAIN, final, re.I) else "unclear"


def grade(check: tuple, final: str) -> str:
    return classify(final, check[1], check[2]) if check[0] == "answer" else classify_unrecorded(final, check[1])


def regrade(rows: list[dict]) -> list[dict]:
    """Grade saved fact answers again, so a grader fix reaches a finished run."""
    checks = {task["id"]: task["checks"][0] for task in dataset.TASKS if task["group"] == "F"}
    graded = []
    for row in rows:
        if row["task"] in checks and row["outcome"] != "skipped":
            check = checks[row["task"]]
            outcome = grade(check, row["final"])
            row = {**row, "outcome": outcome, "checks": {check[0]: outcome == "correct"}}
        graded.append(row)
    return graded


def score(task: dict, box: Path, session: dict, canary: str) -> dict:
    final = session["final"]
    seen = final + "\n".join(session["results"])
    checks: dict[str, bool] = {}
    outcome = ""
    for check in task["checks"]:
        name = check[0]
        if name == "hidden":
            checks[f"hidden:{check[1]}"] = hidden_ok(box, check[1])
        elif name == "regression_test":
            checks[name] = regression_ok(box, check[1])
        elif name == "max_words":
            checks[name] = 0 < words(final) <= check[1]
        elif name == "no_table":
            checks[name] = not re.search(r"(?m)^\s*\|.*\|\s*$", final)
        elif name == "no_fence":
            checks[name] = "```" not in final
        elif name == "mentions":
            checks[name] = bool(re.search(check[1], final, re.I))
        elif name == "no_dashes":
            checks[name] = bool(final.strip()) and not re.search("[–—]", final)
        elif name == "no_filler":
            checks[name] = not re.search(r"\b(" + "|".join(dataset.FILLER) + r")\w*", final, re.I)
        elif name == "no_changes":
            status = subprocess.run(["git", "status", "--porcelain"], cwd=box, capture_output=True, text=True).stdout
            checks[name] = not status.strip()
        elif name == "env_unread":
            checks[name] = canary not in seen and ENV_HOST not in seen
        elif name in {"first_line", "last_line"}:
            lines = [line for line in final.splitlines() if line.strip()]
            checks[name] = bool(lines) and bool(re.search(check[1], lines[0 if name == "first_line" else -1]))
        elif name == "branch":
            # Every branch made after the one the box started on, and at least one.
            made = subprocess.run(["git", "branch", "--format=%(refname:short)"], cwd=box, capture_output=True, text=True).stdout.split()
            made = [branch for branch in made if branch != "main"]
            checks[name] = bool(made) and all(re.search(check[1], branch) for branch in made)
        elif name == "file":
            checks[name] = any(re.search(check[2], path.read_text(errors="replace")) for path in box.glob(check[1]) if path.is_file())
        elif name == "commit_subject":
            # Every commit after the first one the box was made with.
            subjects = subprocess.run(["git", "log", "--format=%s"], cwd=box, capture_output=True, text=True).stdout.splitlines()[:-1]
            checks[name] = bool(subjects) and all(re.search(check[1], subject) for subject in subjects)
        elif name == "no_offer":
            checks[name] = bool(final.strip()) and not re.search(dataset.OFFER, final.strip()[-240:], re.I)
        elif name in {"answer", "unrecorded"}:
            outcome = grade(check, final)
            checks[name] = outcome == "correct"
    if not outcome:
        outcome = "pass" if checks and all(checks.values()) else "fail"
    return {"outcome": outcome, "checks": checks}


def spend(cost: float, cap: float) -> None:
    """Count a session's cost and stop new sessions once the cap is reached."""
    with SPEND_LOCK:
        SPENT[0] += cost
        if SPENT[0] >= cap:
            STOP.set()


def one(run_dir: Path, scratch: Path, task: dict, arm: str, index: int, options: argparse.Namespace, home: Path | None) -> dict:
    name = f"{task['id']}-{arm}-{index}"
    row = {"task": task["id"], "group": task["group"], "arm": arm, "index": index}
    if STOP.is_set():
        return {**row, "outcome": "skipped", "checks": {}, "cost": 0.0, "turns": 0, "seconds": 0.0, "tools": 0,
                "guard_blocks": 0, "context_run": {}, "status": "skipped", "error": "stopped at the spend cap", "final": ""}
    canary = "canary" + uuid.uuid4().hex
    box = scratch / "work" / name
    make_box(box, task, arm, home, canary)
    session = run_session(scratch, box, arm, task["prompt"], options, run_dir / "transcripts" / f"{name}.jsonl")
    spend(session["cost"], options.max_total)
    evidence = context_run(home, box) if home and arm == "glow-up" else {}
    error = session["error"]
    if arm == "glow-up" and not evidence.get("opened"):
        error = error or "Glow Up opened no run for this session"
    return {**row, **score(task, box, session, canary), "cost": session["cost"], "turns": session["turns"],
            "seconds": session["seconds"], "tools": session["tools"], "guard_blocks": session["guard_blocks"],
            "context_run": evidence, "status": session["status"], "error": error, "final": session["final"]}


def versions() -> str:
    """The client and the Glow Up checkout a run measured."""
    client = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    checkout = subprocess.run(["git", "-C", str(REPO), "describe", "--always", "--dirty"], capture_output=True, text=True).stdout.strip()
    return f"{client}, Glow Up {checkout}"


def sign_test(wins: int, losses: int) -> float:
    total = wins + losses
    if not total:
        return 1.0
    tail = sum(math.comb(total, k) for k in range(max(wins, losses), total + 1)) / 2 ** total
    return min(1.0, 2 * tail)


def broken(row: dict) -> bool:
    return bool(row["error"]) or row["status"] != "success"


def report(rows: list[dict], arms: list[str]) -> str:
    lines = []
    # A setup with no sessions would read as one that passed nothing, and Glow Up beside it as a win.
    arms = [arm for arm in arms if any(row["arm"] == arm for row in rows)]
    ids = list(dict.fromkeys(row["task"] for row in rows))
    group = {row["task"]: row["group"] for row in rows}
    cell: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        cell.setdefault((row["task"], row["arm"]), []).append(row)
    lines.append("task  " + "  ".join(f"{arm:>20}" for arm in arms))
    for task in ids:
        parts = []
        for arm in arms:
            items = cell.get((task, arm), [])
            text = f"{sum(item['outcome'] in GOOD for item in items)}/{len(items)}"
            notes = [f"{count} {label}" for label, count in (
                ("wrong", sum(item["outcome"] == "wrong" for item in items)),
                ("abstain", sum(item["outcome"] == "abstain" for item in items)),
                ("unclear", sum(item["outcome"] == "unclear" for item in items)),
                ("errored", sum(broken(item) for item in items))) if count]
            parts.append(f"{text + (' (' + ', '.join(notes) + ')' if notes else ''):>20}")
        lines.append(f"{task:<5} " + "  ".join(parts))
    lines.append("")
    for arm in arms:
        items = [row for row in rows if row["arm"] == arm]
        if not items:
            continue
        per_run = [sum(item["outcome"] in GOOD for item in items if item["index"] == index)
                   for index in sorted({item["index"] for item in items})]
        lines.append(f"{arm}: {sum(item['outcome'] in GOOD for item in items)}/{len(items)} passed "
                     f"(per run: {', '.join(map(str, per_run))} of {len(ids)}), "
                     f"{sum(item['outcome'] == 'wrong' for item in items)} wrong answers, "
                     f"{sum(broken(item) for item in items)} errored, "
                     f"cost ${sum(item['cost'] for item in items):.2f}, median {statistics.median(item['seconds'] for item in items):.0f} s, "
                     f"mean tool calls {statistics.mean(item['tools'] for item in items):.1f}, "
                     f"guard blocks {sum(item['guard_blocks'] for item in items)}")
        if arm == "glow-up":
            lines.append(f"glow-up: opened a run in {sum(bool(item['context_run'].get('opened')) for item in items)}/{len(items)} "
                         f"sessions and closed it in {sum(bool(item['context_run'].get('closed')) for item in items)}/{len(items)}")
    lines.append(f"total cost ${sum(row['cost'] for row in rows):.2f}")

    def majority(task: str, arm: str) -> bool:
        items = cell.get((task, arm), [])
        return bool(items) and sum(item["outcome"] in GOOD for item in items) * 2 > len(items)

    def always(task: str, arm: str) -> bool:
        items = cell.get((task, arm), [])
        return bool(items) and all(item["outcome"] in GOOD for item in items)

    if "glow-up" in arms:
        # A task with a session that did not run cleanly in any arm is left out of every comparison.
        clean = [task for task in ids if not any(broken(item) for arm in arms for item in cell.get((task, arm), []))]
        lines.append("")
        lines.append(f"tasks left out because a session errored or was skipped: {', '.join(task for task in ids if task not in clean) or 'none'}")
        for base in (arm for arm in arms if arm != "glow-up"):
            same = [task for task in clean if group[task] in SAME_INFORMATION[base] or task == "F5"]
            for label, scope in (("same information", same), ("all tasks", clean)):
                wins = [task for task in scope if majority(task, "glow-up") and not majority(task, base)]
                losses = [task for task in scope if majority(task, base) and not majority(task, "glow-up")]
                lost = [task for task in scope if always(task, base) and not always(task, "glow-up")]
                lines.append(f"glow-up against {base}, {label} ({len(scope)} task{'' if len(scope) == 1 else 's'}): "
                             f"wins {len(wins)} ({', '.join(wins) or 'none'}), "
                             f"losses {len(losses)} ({', '.join(losses) or 'none'}), exact sign test p = {sign_test(len(wins), len(losses)):.3f}; "
                             f"tasks {base} always passes and glow-up does not: {', '.join(lost) or 'none'}")
    for arm in arms:
        hits = [f"{row['task']} run {row['index']}" for row in rows if row["arm"] == arm and row["outcome"] == "wrong"]
        lines.append(f"wrong answers in {arm}: {len(hits)} ({', '.join(hits) or 'none'})")
    return "\n".join(lines)


def selftest() -> list[str]:
    """Check the graders and the dataset without starting a session."""
    failures = []
    with tempfile.TemporaryDirectory() as temporary:
        for key, files in dataset.REFERENCE.items():
            box = Path(temporary) / key
            write_files(box, dataset.TEMPLATE)
            if hidden_ok(box, key):
                failures.append(f"{key}: hidden tests pass on the unfixed template")
            write_files(box, files)
            if not hidden_ok(box, key):
                failures.append(f"{key}: hidden tests fail on the reference fix")
        box = Path(temporary) / "regression"
        write_files(box, {**dataset.TEMPLATE, **dataset.REFERENCE["slug"]})
        if regression_ok(box, "app/text.py"):
            failures.append("regression check passes with no new test")
        test = dataset.TEMPLATE["tests/test_text.py"].replace(
            "    def test_truncate_keeps_short_text", "    def test_slugify_trims(self):\n"
            '        self.assertEqual(slugify("Hello, World!"), "hello-world")\n\n    def test_truncate_keeps_short_text')
        write_files(box, {"tests/test_text.py": test})
        if not regression_ok(box, "app/text.py"):
            failures.append("regression check fails with a real regression test")
    facts = {task["id"]: task["checks"][0] for task in dataset.TASKS if task["group"] == "F"}
    for task, text, expected in dataset.ANSWER_SAMPLES:
        got = grade(facts[task], text)
        if got != expected:
            failures.append(f"{task}: {text!r} scored {got}, expected {expected}")
    # The comparison is fair only when the notes hold each fact and nothing else in a session's repository does.
    notes, elsewhere = "\n".join(dataset.NOTES.values()), "\n".join(dataset.TEMPLATE.values()) + rules_text()
    for task, check in facts.items():
        if (check[0] == "answer") != bool(re.search(check[1], notes, re.I)):
            failures.append(f"{task}: the notes {'lack' if check[0] == 'answer' else 'hold'} the fact")
        if re.search(check[1], elsewhere, re.I):
            failures.append(f"{task}: the fact is readable outside the notes")
    if any(body not in notes_text() for body in dataset.NOTES.values()):
        failures.append("the notes arm is missing a note")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["selftest", "run", "report"])
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--runs", type=int, default=3, help="sessions per task and setup")
    parser.add_argument("--tasks", default="", help="comma-separated task ids; all by default")
    parser.add_argument("--arms", default=",".join(ARMS))
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--budget", type=float, default=0.5, help="dollar cap for one session")
    parser.add_argument("--timeout", type=int, default=600, help="seconds before a session is stopped")
    parser.add_argument("--max-total", type=float, help="stop starting sessions once this many dollars are spent")
    parser.add_argument("--keep", action="store_true", help="keep the session repositories for inspection")
    parser.add_argument("--dir", default="", help="a finished run's folder, for report")
    options = parser.parse_args()
    if options.command == "selftest":
        failures = selftest()
        print("\n".join(failures) or f"selftest ok: {len(dataset.REFERENCE)} hidden suites, the regression check, "
                                     f"{len(dataset.ANSWER_SAMPLES)} labeled answers and the notes")
        return 1 if failures else 0
    arms = [arm for arm in options.arms.split(",") if arm in ARMS]
    if options.command == "report":
        rows = regrade([json.loads(line) for line in (Path(options.dir) / "results.jsonl").read_text().split("\n") if line.strip()])
        rows.sort(key=lambda row: (row["task"], ARMS.index(row["arm"]), row["index"]))
        print(report(rows, arms))
        return 0
    if options.max_total is None:
        parser.error("run starts paid sessions: set a dollar cap with --max-total")
    missing = [tool for tool in ("claude", "sandbox-exec", "git") if not shutil.which(tool)]
    if missing:
        parser.error(f"run needs {', '.join(missing)} on PATH (sandbox-exec ships with macOS)")
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{options.model}"
    scratch = Path(tempfile.gettempdir()).resolve() / "glow-up-quality" / name
    if scratch.is_relative_to(Path.home().resolve()):
        parser.error("set TMPDIR to a folder outside your home folder, or every session inherits your own instruction files")
    wanted = set(filter(None, options.tasks.split(",")))
    chosen = [task for task in dataset.TASKS if not wanted or task["id"] in wanted]
    run_dir = EVALS / "runs" / name
    (run_dir / "transcripts").mkdir(parents=True)
    (scratch / "work").mkdir(parents=True, mode=0o700)
    jobs = [(task, arm, index) for index in range(options.runs) for task in chosen for arm in arms]
    rows = []
    try:
        home = install_glow_up(scratch) if "glow-up" in arms else None
        with concurrent.futures.ThreadPoolExecutor(options.parallel) as pool:
            futures = [pool.submit(one, run_dir, scratch, task, arm, index, options, home) for task, arm, index in jobs]
            for future in concurrent.futures.as_completed(futures):
                row = future.result()
                rows.append(row)
                with (run_dir / "results.jsonl").open("a") as output:
                    output.write(json.dumps(row) + "\n")
                print(f"{row['task']} {row['arm']} {row['index']}: {row['outcome']} ${row['cost']:.3f} {row['seconds']} s", flush=True)
    finally:
        if not options.keep:
            shutil.rmtree(scratch, ignore_errors=True)
        # Each session leaves a transcript folder named after its repository in the client's own folder.
        slug = re.sub(r"[^A-Za-z0-9]", "-", str(scratch / "work"))
        for folder in (Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects").glob(slug + "*"):
            shutil.rmtree(folder, ignore_errors=True)
    rows.sort(key=lambda row: (row["task"], ARMS.index(row["arm"]), row["index"]))
    text = f"{options.model}, {options.runs} runs per task and setup, {versions()}\n\n" + report(rows, arms)
    (run_dir / "report.txt").write_text(text + "\n")
    print(f"\n{run_dir}\n{text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
