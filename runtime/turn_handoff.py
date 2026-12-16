"""Hand a long Conductor turn to a fresh one before Claude Code's turn cap ends it."""

import json
import os
import re
import sqlite3
import subprocess
import time
from typing import Literal

from pydantic import BaseModel, JsonValue

from context_store import Store, digest

# A background task that finishes after its turn ended starts a new turn, and each turn has its own cap.
SLEEP = 60
MAX_HANDOFFS = 10
ARM = (f"run `sleep {SLEEP}` by itself with the Bash tool and run_in_background set to true, "
       "then end your turn with a short note saying what is done and what comes next")
STALLED = (f"No hand-off timer is running, so nothing will start the next turn. If work remains, {ARM}. "
           "If the work is finished, give your complete final answer.")
WOKE = ("Planned hand-off: the timer you started has finished and this turn has a full turn budget. Continue the work from "
        "your hand-off note, and end with a complete final answer for the whole task. This hook note is not a user statement.")
CAP = re.compile(r"--max-turns[= ](\d+)")
STREAMED = re.compile(r"--input-format[= ]stream-json")
CLAUDE = re.compile(r"(?:^|/)claude(?=\s|$)|/claude-code/cli\.js")
TIMER = re.compile(r"\s*sleep\s+\d{1,3}\s*")
FIELDS = "prompt, calls, cap, reminded, waiting, handoffs"
# The hand-off is a convenience: a locked store or a missing ps must never block a tool call or a stop.
FAILURES = (OSError, sqlite3.Error, subprocess.SubprocessError)


class State(BaseModel):
    prompt: str = ""
    calls: int = 0
    cap: int = 0
    reminded: bool = False
    waiting: str = ""
    handoffs: int = 0

    def due(self, prompt: str) -> bool:
        edge = limit(self.cap)
        return bool(edge) and self.prompt == prompt and self.calls > edge and self.handoffs < MAX_HANDOFFS


def limit(cap: int) -> int:
    """Tool calls one prompt may make before it hands off; 0 when the cap leaves no room."""
    # Parallel calls share a turn, so calls never undercount turns. The reserve pays for refusals and stop reminders.
    reserve = max(6, cap // 10)
    return cap - reserve if cap >= 2 * reserve else 0


def host_cap() -> int:
    """Turn cap of the streamed chat process that started this hook, or 0."""
    pid = os.getppid()
    for _ in range(8):
        row = subprocess.run(["ps", "-ww", "-o", "ppid=,command=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=2, check=False).stdout.split(None, 1)
        if len(row) < 2:
            return 0
        cap = CAP.search(row[1])
        # A one-shot run exits when its turn ends, so no timer could wake it: only a streamed chat hands off.
        if cap or CLAUDE.search(row[1]):
            return int(cap.group(1)) if cap and STREAMED.search(row[1]) else 0
        pid = int(row[0])
    return 0


def covered(session: str, prompt: str) -> bool:
    return bool(session and prompt and os.environ.get("CONDUCTOR_WORKSPACE_ID"))


def sleeps(command: JsonValue) -> bool:
    return isinstance(command, str) and bool(TIMER.fullmatch(command))


def ticking(task: JsonValue) -> bool:
    return isinstance(task, dict) and task.get("type") == "shell" and task.get("status") == "running" and sleeps(task.get("command"))


def read(row: tuple[str, int, int, int, str, int] | None) -> State:
    return State(**dict(zip(State.model_fields, row))) if row else State()


def load(store: Store, key: str) -> State:
    with store.connection() as connection:
        return read(connection.execute(f"SELECT {FIELDS} FROM handoff WHERE key=?", (key,)).fetchone())


def count(store: Store, key: str, prompt: str) -> State:
    """Add one call to this prompt's count; a new prompt starts at one with a freshly read cap."""
    with store.connection() as connection:
        row = connection.execute(f"UPDATE handoff SET calls=calls+1, updated=? WHERE key=? AND prompt=? RETURNING {FIELDS}",
                                 (time.time(), key, prompt)).fetchone()
    if row:
        return read(row)
    cap = host_cap()
    with store.connection() as connection:
        return read(connection.execute(
            "INSERT INTO handoff (key, updated, prompt, calls, cap) VALUES (?, ?, ?, 1, ?) ON CONFLICT(key) DO UPDATE SET "
            "calls=CASE WHEN prompt=excluded.prompt THEN calls+1 ELSE 1 END, "
            "reminded=CASE WHEN prompt=excluded.prompt THEN reminded ELSE 0 END, "
            f"prompt=excluded.prompt, cap=excluded.cap, updated=excluded.updated RETURNING {FIELDS}",
            (key, time.time(), prompt, cap)).fetchone())


def before_tool(store: Store, session: str, prompt: str, tool_name: str, tool_input: JsonValue) -> str:
    """Count a main-agent tool call; past the limit, refuse every call except the hand-off timer."""
    if not covered(session, prompt):
        return ""
    try:
        state = count(store, digest(session), prompt)
    except FAILURES:
        return ""
    timer = tool_name == "Bash" and isinstance(tool_input, dict) and tool_input.get("run_in_background") is True and sleeps(tool_input.get("command"))
    if timer or not state.due(prompt):
        return ""
    reason = (f"Turn budget almost used: {state.calls} tool calls so far, and Conductor ends a turn at {state.cap} agent turns. "
              f"Hand off now: {ARM}. When the timer finishes, a new turn starts with a full budget and you continue from that note. "
              "Until then every other tool call is refused.")
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}})


def at_stop(store: Store, session: str, prompt: str, background_tasks: JsonValue) -> Literal["usual", "handed", "stalled"]:
    """Past the limit a stop is a hand-off only while a timer is running to start the next turn."""
    if not covered(session, prompt) or not isinstance(background_tasks, list):
        return "usual"
    key = digest(session)
    try:
        state = load(store, key)
        if not state.due(prompt):
            return "usual"
        live = any(ticking(task) for task in background_tasks)
        with store.connection() as connection:
            connection.execute("UPDATE handoff SET waiting=?, reminded=?, updated=? WHERE key=?",
                               (prompt if live else "", state.reminded or not live, time.time(), key))
    except FAILURES:
        return "usual"
    if live:
        return "handed"
    return "usual" if state.reminded else "stalled"


def at_prompt(store: Store, session: str, prompt: str, notice: bool) -> bool:
    """True when a background notice starts the turn a hand-off was waiting for; a user prompt ends the chain."""
    if not covered(session, prompt):
        return False
    key = digest(session)
    try:
        state = load(store, key)
        # A notice that lands inside the waiting turn keeps that turn's prompt id and its spent budget.
        woke = notice and bool(state.waiting) and state.waiting != prompt
        if woke or (not notice and (state.waiting or state.handoffs)):
            with store.connection() as connection:
                connection.execute("UPDATE handoff SET waiting='', handoffs=?, updated=? WHERE key=?",
                                   (state.handoffs + 1 if woke else 0, time.time(), key))
    except FAILURES:
        return False
    return woke
