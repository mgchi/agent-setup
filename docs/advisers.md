# Advisers

An adviser is a separate Claude or Codex process that reviews the lead agent's
work. It has no tools and cannot approve an action. The lead makes every edit
and decides what to do with the advice.

Each adviser runs through its own client, in a temporary session: Claude with
`--no-session-persistence`, Codex with `--ephemeral`. Your provider's data
retention policy still applies.

## Turning advice on

New projects start with advisers off.

```sh
glow-up project add my-project /path/to/project --advisers on
glow-up project add my-project /path/to/project --advisers off
```

Registering a project again without the option keeps its choice. A project
entry you write by hand in the settings file gets advisers unless it says
`"advisers": false`. An unregistered folder gets advice only when the prompt
asks for it.

For one task, put one of these lines in the prompt:

| Line | Effect |
| --- | --- |
| `team: both` | Ask Claude and Codex |
| `team: claude` or `team: codex` | Ask one |
| `team: off` | Ask neither |
| `team-codex-model: <model>` | Use this Codex model for the task |
| `team-codex-effort: high` | Use this Codex effort for the task |

`team-claude-model:` and `team-claude-effort:` work the same way.

## Models and effort

The README names the current defaults. A new installation saves
`toolkit-default` for each model and effort, so an update also moves you to
newer defaults. If you saved a model, it stays, and `./install` tells you when
it differs from the default.

```sh
glow-up adviser list                           # models, effort and client versions
glow-up adviser set codex --model gpt-6-astra  # pin a model your account supports
glow-up adviser set claude --effort high
glow-up adviser reset codex                    # follow the default again
glow-up adviser test                           # one small real call per adviser
```

`adviser list` flags a client that is too old for the default model. `adviser
test` uses each adviser's model and effort exactly as a task would.

Add `--project my-project` to change or inspect one project. A project reset
goes back to the machine settings. Effort accepts `low`, `medium`, `high`,
`xhigh`, `max` and `toolkit-default`. Each client and model decides which of
those it supports.

## Waits

The lead waits for advice for a bounded time, then finishes with whatever
arrived.

- `review --wait` and `collect --wait` wait `adviser_wait` seconds, 50 by
  default. `--wait 300` sets a longer wait for one review.
- The wait can never exceed `call_timeout`.
- One call returns within 90 seconds. If the receipt says `wait_again` is true,
  run `collect` again with the same option to use the time that is left.
- A failed adviser cools down before the next call. `adviser_cooldowns` sets
  the seconds per kind of failure.
- Each provider runs one call at a time. `adviser_concurrency.codex` and
  `adviser_concurrency.claude` allow up to four, which can raise usage.

`glow-up adviser stats` counts busy results and replies that arrived after the
wait ended or after the lead checkpointed. It reads the assessment and the
latest review in each of the newest `max_runs` runs.

## What advisers see

Advisers get a sanitized task, the draft answer and the evidence the lead
chose. They never get the context packet. A `glow-up review` command can add
three kinds of evidence:

| Option | Sends |
| --- | --- |
| `--evidence <file>` | An excerpt the lead wrote |
| `--diff` | Tracked changes since the branch left `origin/main`, committed or not, cut to 18,000 characters. With no `origin/main`, uncommitted changes only. Paths that look like secrets and symlinks are left out |
| `--repo-file <path>` | The committed text of one file, up to eight files per review. Off by default |

To allow `--repo-file` for a project:

```sh
glow-up project add my-project /path/to/repo --adviser-access selected-files
```

The lead sends those files to the hosted advisers, so read each file first and
confirm the project allows sharing it.

- Private folders, hidden paths, credentials, symlinks and untracked files
  cannot be shared.
- A review with `--repo-file` is refused when its evidence passes 18,000
  bytes. Without it, longer evidence is cut to 18,000 characters.
- `--adviser-access none` turns file sharing off again. `--evidence` and
  `--diff` work under either setting.

## Exchange

Set a project's `collaboration` to `exchange` in the settings file to add one
round where each adviser reads the other's assessment. The round follows the
first assessment and runs only when both advisers answered. A review has no
exchange round. If the exchange fails, the independent advice is kept. The
default is `advisory`.
