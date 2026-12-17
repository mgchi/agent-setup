# How do I get a second opinion from Codex inside Claude Code?

Install Glow Up and add a line reading `team: codex` to your prompt. Claude
Code sends Codex a sanitized task and its draft answer, waits a bounded time
for the reply, and decides what to do with the advice.

## What you need

- Claude Code and Codex CLI, both installed and signed in. Each adviser runs
  through its own client.
- Git and [uv](https://docs.astral.sh/uv/getting-started/installation/).
- Codex CLI 0.171.0 or newer for the default adviser model, `gpt-6.3-astra`.

## Set it up

```sh
git clone https://github.com/mgchi/glow-up.git
./glow-up/install --brief
~/.local/bin/glow-up project add my-project /path/to/project --brief
~/.local/bin/glow-up adviser test
```

`adviser test` makes one small real call per adviser, so you know the reply
arrives before you rely on it.

## Ask for the review

Put the line in any prompt:

```text
Fix the retry bug in the upload client.
team: codex
```

`team: both` asks Claude and Codex. To get advice on every task in a project,
turn it on once:

```sh
glow-up project add my-project /path/to/project --advisers on
```

It works the other way too. In a Codex session, `team: claude` asks Claude.

## What Codex sees and does

- It gets a sanitized task, the draft answer and the evidence Claude chose.
  It never gets your context packet.
- It runs without tools in a temporary session. It cannot edit files or
  approve an action.
- Claude waits 50 seconds by default. If Codex fails or runs past the wait,
  Claude finishes without it.

Adviser calls use your Codex account and can cost money.

[Advisers](advisers.md) covers models, effort, waits and sharing repository
files.
