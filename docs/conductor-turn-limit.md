# What does "Reached maximum number of turns" mean in Conductor?

Conductor starts each Claude Code chat with a cap on turns, 1,000 today, and
stops the agent when one prompt uses it up. Your next message starts with a
full budget, so reply "continue" to resume. With Glow Up installed, the agent
hands long work to a fresh turn before it reaches the cap.

## Why it happens

A turn is one step of the agent's work, roughly one tool call. A long task (a
large refactor, a long test loop) can use all 1,000 on one prompt. Conductor
passes the cap when it starts the chat. Its FAQ, troubleshooting and agent
behavior pages did not mention the cap or a setting for it when we checked on
2026-12-16.

Edits made before the stop stay in the workspace.

## Without Glow Up

- Reply "continue". The cap applies to each prompt.
- Split a large request into smaller prompts.
- Have the agent give long searches to subagents. Their turns do not count
  against the chat's cap.

## With Glow Up

Glow Up reads the cap from the chat's own process and hands the turn over
before the cap ends it:

- It counts the main agent's tool calls for each prompt.
- With a tenth of the cap left (900 calls of 1,000), it refuses further tool
  calls and tells Claude to start a short background timer, then end the turn
  with a note on what is done and what comes next.
- When the timer finishes, Claude continues from that note with a full budget.
- After 10 hand-offs in a row with no message from you, Glow Up steps aside
  and Conductor's cap applies again.

There is nothing to configure. Install Glow Up and restart the chat:

```sh
git clone https://github.com/mgchi/glow-up.git
./glow-up/install --brief
```

## Limits

This covers the main Claude Code agent of a Conductor chat. Terminal sessions,
one-shot `claude -p` runs, subagents and Codex are unaffected.

[Sessions and checkpoints](sessions.md#long-turns) has the details.
