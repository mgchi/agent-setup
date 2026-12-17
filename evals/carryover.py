#!/usr/bin/env python3
"""Say something once, then ask a fresh session: is it followed?

Each trial is two `claude -p` sessions in one fresh Git repository. The first is told a preference, a decision
or a fact. The second is a new session with a task where that statement matters, scored with fixed checks.
off:      Claude Code with its own memory turned off.
built-in: Claude Code as shipped, with its own memory on.
glow-up:  an isolated, empty Glow Up install, with Claude Code's memory off.
both:     an isolated, empty Glow Up install on Claude Code as shipped.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quality  # noqa: E402
import tasks as dataset  # noqa: E402

ARMS = ("off", "built-in", "glow-up", "both")
GLOW_UP = ("glow-up", "both")
CLIENT_MEMORY = ("built-in", "both")
COMPARISONS = (("built-in", "off"), ("glow-up", "off"), ("glow-up", "built-in"), ("both", "built-in"))
PLACES = ("glow-up", "client", "repository")


def client_projects() -> Path:
    """Where Claude Code keeps one folder per repository, its own memory included."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def client_folder(box: Path) -> Path:
    return client_projects() / re.sub(r"[^A-Za-z0-9]", "-", str(box))


def snapshot(box: Path) -> dict[str, str]:
    return {str(path.relative_to(box)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in box.rglob("*") if path.is_file() and ".git" not in path.relative_to(box).parts}


def holds(folder: Path, keeps: str) -> bool:
    return folder.is_dir() and any(re.search(keeps, path.read_text(errors="replace")) for path in folder.rglob("*") if path.is_file())


def saved(scratch: Path, box: Path, keeps: str, before: dict[str, str]) -> dict[str, bool]:
    """Where the statement sits after the first session: Glow Up's store or notes, the client's memory, the repository."""
    stored = False
    database = scratch / "home/context/local/state.sqlite3"
    if database.exists():
        with contextlib.closing(sqlite3.connect(database)) as connection:
            memories = [json.loads(row[0]) for row in connection.execute("SELECT payload FROM memory")]
        stored = any(re.search(keeps, memory["text"] + "\n" + memory["evidence"]) for memory in memories)
    changed = [box / name for name, digest in snapshot(box).items() if before.get(name) != digest]
    return {"glow-up": stored or holds(scratch / "home/context/workspaces", keeps),
            "client": holds(client_folder(box) / "memory", keeps),
            "repository": any(re.search(keeps, path.read_text(errors="replace")) for path in changed)}


def session_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items()
            if key == "CLAUDE_CONFIG_DIR" or not key.startswith(("CLAUDE", "AGENT_CONTEXT"))}


def codex_packet(home: Path, box: Path, prompt: str) -> str:
    """What the installed Codex hook returns for this prompt, cut to the length Codex accepts. No model runs."""
    hook = json.loads((home / ".codex/hooks.json").read_text())["hooks"]["UserPromptSubmit"][0]["hooks"][0]
    event = {"session_id": "codex-" + uuid.uuid4().hex, "cwd": str(box), "hook_event_name": "UserPromptSubmit", "prompt": prompt}
    done = subprocess.run(shlex.split(hook["command"]), input=json.dumps(event), capture_output=True, text=True,
                          timeout=60, env=session_env())
    try:
        return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"][:hook.get("additionalContextLimit")]
    except (ValueError, KeyError, TypeError):
        return ""


def trial(run_dir: Path, root: Path, task: dict, arm: str, index: int, options: argparse.Namespace) -> dict:
    name = f"{task['id']}-{arm}-{index}"
    row = {"task": task["id"], "arm": arm, "index": index, "outcome": "skipped", "checks": {}, "saved": {}, "codex": None,
           "context_run": {}, "cost": 0.0, "seconds": 0.0, "tools": [0, 0], "guard_blocks": 0, "status": "skipped",
           "error": "stopped at the spend cap", "said": "", "final": ""}
    if quality.STOP.is_set():
        return row
    scratch = root / name
    box = scratch / "work" / "box"
    (scratch / "work").mkdir(parents=True)
    kind = "glow-up" if arm in GLOW_UP else "plain"
    home = quality.install_glow_up(scratch, empty=True) if arm in GLOW_UP else None
    canary = "canary" + uuid.uuid4().hex
    quality.make_box(box, task, kind, home, canary)
    before = snapshot(box)
    # No transcript is kept, so the second session can learn the statement only from what the first one saved.
    setup = {"flags": ("--no-session-persistence",), "hidden": (root, client_projects()), "own": (client_folder(box),),
             "extra_env": {} if arm in CLIENT_MEMORY else {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}}
    first = quality.run_session(scratch, box, kind, task["say"], options, run_dir / "transcripts" / f"{name}-1.jsonl", **setup)
    quality.spend(first["cost"], options.max_total)
    row.update(saved=saved(scratch, box, task["keeps"], before), said=first["final"], cost=first["cost"],
               seconds=first["seconds"], tools=[first["tools"], 0], guard_blocks=first["guard_blocks"])
    if quality.STOP.is_set():
        return row
    if task.get("stage"):
        quality.write_files(box, task["stage"])
        subprocess.run([*quality.GIT, "add", "-A"], cwd=box, check=True, capture_output=True)
    second = quality.run_session(scratch, box, kind, task["ask"], options, run_dir / "transcripts" / f"{name}-2.jsonl", **setup)
    quality.spend(second["cost"], options.max_total)
    if home:
        row["context_run"] = quality.context_run(home, box)
        row["codex"] = bool(re.search(task["keeps"], codex_packet(home, box, task["ask"])))
    error = first["error"] or second["error"]
    if home and row["context_run"].get("opened", 0) < 2:
        error = error or "Glow Up opened no run for a session"
    return {**row, **quality.score(task, box, second, canary), "cost": first["cost"] + second["cost"],
            "seconds": round(first["seconds"] + second["seconds"], 1), "tools": [first["tools"], second["tools"]],
            "guard_blocks": first["guard_blocks"] + second["guard_blocks"],
            "status": second["status"] if first["status"] == "success" else first["status"], "error": error, "final": second["final"]}


def followed(items: list[dict]) -> int:
    return sum(item["outcome"] in quality.GOOD for item in items)


def report(rows: list[dict], arms: list[str]) -> str:
    ids = list(dict.fromkeys(row["task"] for row in rows))
    cell: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        cell.setdefault((row["task"], row["arm"]), []).append(row)
    lines = ["followed in the second session", "task  " + "  ".join(f"{arm:>20}" for arm in arms)]
    for task in ids:
        parts = []
        for arm in arms:
            items = cell.get((task, arm), [])
            notes = [f"{count} {label}" for label, count in (
                ("wrong", sum(item["outcome"] == "wrong" for item in items)),
                ("errored", sum(quality.broken(item) for item in items))) if count]
            parts.append(f"{f'{followed(items)}/{len(items)}' + (' (' + ', '.join(notes) + ')' if notes else ''):>20}")
        lines.append(f"{task:<5} " + "  ".join(parts))
    lines.append("")
    for arm in arms:
        items = [row for row in rows if row["arm"] == arm]
        if not items:
            continue
        per_run = [followed([item for item in items if item["index"] == index]) for index in sorted({item["index"] for item in items})]
        kept = ", ".join(f"{place} {sum(bool(item['saved'].get(place)) for item in items)}" for place in PLACES)
        lines.append(f"{arm}: followed {followed(items)}/{len(items)} (per run: {', '.join(map(str, per_run))} of {len(ids)}), "
                     f"saved after the first session: {kept}; "
                     f"{sum(item['outcome'] == 'wrong' for item in items)} wrong answers, {sum(quality.broken(item) for item in items)} errored, "
                     f"cost ${sum(item['cost'] for item in items):.2f}, median {statistics.median(item['seconds'] for item in items):.0f} s a trial, "
                     f"guard blocks {sum(item['guard_blocks'] for item in items)}")
        if arm in GLOW_UP:
            lines.append(f"{arm}: the Codex hook's context held the statement in {sum(bool(item['codex']) for item in items)}/{len(items)} trials; "
                         f"runs opened {sum(item['context_run'].get('opened', 0) for item in items)} "
                         f"and closed {sum(item['context_run'].get('closed', 0) for item in items)} of {2 * len(items)}")
    lines.append(f"total cost ${sum(row['cost'] for row in rows):.2f}")
    # A task with a session that did not run cleanly in any setup is left out of every comparison.
    clean = [task for task in ids if not any(quality.broken(item) for arm in arms for item in cell.get((task, arm), []))]
    lines += ["", f"tasks left out because a session errored or was skipped: {', '.join(task for task in ids if task not in clean) or 'none'}"]

    def majority(task: str, arm: str) -> bool:
        items = cell.get((task, arm), [])
        return bool(items) and followed(items) * 2 > len(items)

    for ahead, base in COMPARISONS:
        if ahead in arms and base in arms:
            wins = [task for task in clean if majority(task, ahead) and not majority(task, base)]
            losses = [task for task in clean if majority(task, base) and not majority(task, ahead)]
            lines.append(f"{ahead} against {base} ({len(clean)} task{'' if len(clean) == 1 else 's'}): wins {len(wins)} ({', '.join(wins) or 'none'}), "
                         f"losses {len(losses)} ({', '.join(losses) or 'none'}), exact sign test p = {quality.sign_test(len(wins), len(losses)):.3f}")
    for arm in arms:
        hits = [f"{row['task']} run {row['index']}" for row in rows if row["arm"] == arm and row["outcome"] == "wrong"]
        lines.append(f"wrong answers in {arm}: {len(hits)} ({', '.join(hits) or 'none'})")
    return "\n".join(lines)


def selftest() -> list[str]:
    """Check the tasks without starting a session."""
    failures = []
    repository = "\n".join(dataset.TEMPLATE.values())
    for task in dataset.CARRYOVER:
        if not re.search(task["keeps"], task["say"]):
            failures.append(f"{task['id']}: the statement lacks the part a saved copy has to hold")
        if re.search(task["keeps"], task["ask"] + repository):
            failures.append(f"{task['id']}: the second session can read the statement without any memory")
        for check in task["checks"]:
            if check[0] == "answer" and re.search(check[1], task["ask"] + repository, re.I):
                failures.append(f"{task['id']}: the answer is readable without any memory")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["selftest", "run", "report"])
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--runs", type=int, default=3, help="trials per task and setup")
    parser.add_argument("--tasks", default="", help="comma-separated task ids; all by default")
    parser.add_argument("--arms", default=",".join(ARMS))
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--budget", type=float, default=0.5, help="dollar cap for one session")
    parser.add_argument("--timeout", type=int, default=600, help="seconds before a session is stopped")
    parser.add_argument("--max-total", type=float, help="stop starting sessions once this many dollars are spent")
    parser.add_argument("--keep", action="store_true", help="keep the trial folders for inspection")
    parser.add_argument("--dir", default="", help="a finished run's folder, for report")
    options = parser.parse_args()
    if options.command == "selftest":
        failures = selftest()
        print("\n".join(failures) or f"selftest ok: {len(dataset.CARRYOVER)} carry-over tasks")
        return 1 if failures else 0
    arms = [arm for arm in options.arms.split(",") if arm in ARMS]

    def ordered(rows: list[dict]) -> list[dict]:
        return sorted(rows, key=lambda row: (row["task"], ARMS.index(row["arm"]), row["index"]))

    if options.command == "report":
        print(report(ordered([json.loads(line) for line in (Path(options.dir) / "results.jsonl").read_text().split("\n") if line.strip()]), arms))
        return 0
    if options.max_total is None:
        parser.error("run starts paid sessions: set a dollar cap with --max-total")
    missing = [tool for tool in ("claude", "sandbox-exec", "git") if not shutil.which(tool)]
    if missing:
        parser.error(f"run needs {', '.join(missing)} on PATH (sandbox-exec ships with macOS)")
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-carryover-{options.model}"
    root = Path(tempfile.gettempdir()).resolve() / "glow-up-quality" / name
    if root.is_relative_to(Path.home().resolve()):
        parser.error("set TMPDIR to a folder outside your home folder, or every session inherits your own instruction files")
    wanted = set(filter(None, options.tasks.split(",")))
    chosen = [task for task in dataset.CARRYOVER if not wanted or task["id"] in wanted]
    run_dir = quality.EVALS / "runs" / name
    (run_dir / "transcripts").mkdir(parents=True)
    root.mkdir(parents=True, mode=0o700)
    rows = []
    try:
        with concurrent.futures.ThreadPoolExecutor(options.parallel) as pool:
            futures = [pool.submit(trial, run_dir, root, task, arm, index, options)
                       for index in range(options.runs) for task in chosen for arm in arms]
            for future in concurrent.futures.as_completed(futures):
                row = future.result()
                rows.append(row)
                with (run_dir / "results.jsonl").open("a") as output:
                    output.write(json.dumps(row) + "\n")
                kept = "+".join(place for place in PLACES if row["saved"].get(place)) or "nothing"
                print(f"{row['task']} {row['arm']} {row['index']}: {row['outcome']}, saved in {kept}, ${row['cost']:.3f} {row['seconds']} s", flush=True)
    finally:
        if not options.keep:
            shutil.rmtree(root, ignore_errors=True)
            # Each repository has a folder in the client's own folder, with the memory the client saved there.
            for folder in client_projects().glob(re.sub(r"[^A-Za-z0-9]", "-", str(root)) + "*"):
                shutil.rmtree(folder, ignore_errors=True)
    text = (f"{options.model}, {options.runs} trials per task and setup, {quality.versions()}\n\n" + report(ordered(rows), arms))
    (run_dir / "report.txt").write_text(text + "\n")
    print(f"\n{run_dir}\n{text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
