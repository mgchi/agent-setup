# Glow Up

[![Checks](https://github.com/mgchi/glow-up/actions/workflows/ci.yml/badge.svg)](https://github.com/mgchi/glow-up/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Local memory and a second opinion for Claude Code and Codex.

Glow Up keeps your preferences and project knowledge in a folder on your
computer. Each session loads the part that fits the task. When you state a
preference or settle a decision, the agent saves it for next time. Claude and
Codex can also review a draft answer as independent advisers.

![One session is told to start every commit message with a prefix. A new session commits with that prefix.](docs/demo.svg)

The replies come from one trial of the [carry-over test](evals/README.md),
cut where marked.

## What you get

- **Context that carries over.** Personal preferences apply in every project.
  Each project keeps its own notes, and its Git worktrees share them.
- **A second opinion.** Claude and Codex can assess a task and review a draft
  answer. Your main agent still makes every edit and the final call.
- **Memory that stays small.** The agent saves what you state for later,
  accepted decisions and verified lessons, each with its evidence. `glow-up
  memory list` shows every entry, and retention and storage are capped.
- **A disclosure guard.** Hooks check tool calls for text from your private
  context, and one command checks staged commits.
- **A careful installer.** It keeps your existing settings and backs up the
  settings, hook and instruction files it changes. A second run leaves them
  unchanged.
- **Codex trust saved for you.** Registering a project saves it as trusted in
  Codex, so a session there skips the "Trust this folder?" screen. If the
  setting cannot be saved safely, the command prints the line to add.
- **Long Conductor turns continue.** In a Conductor chat, before the turn cap
  ends a Claude Code turn, the agent hands the work to a fresh turn, up to ten
  times per request.

## Does it help?

The [quality test](evals/README.md) ran 17 made-up tasks three times each on
`claude-haiku-5-5`. Plain Claude Code passed 33 of 51 sessions, a hand-written
rules file 39 and Glow Up 51. A rules file with every project note pasted in
also passed 51, so with a small set of notes Glow Up matches a file you keep
by hand. Its part is keeping that information current and loading it in both
clients. The page has the method, the limits and the command to rerun it.

The [carry-over test](evals/README.md#carry-over-test) tells one session a
preference, a decision or a fact, then gives a fresh session a task where it
matters: 30 statements, three trials each, on the same model. Claude Code with
its own memory followed 57 of 90. Glow Up with that memory off followed 85,
better on 10 statements and worse on none. On the six statements worded after
its save rules were final the counts were 14 and 18 of 18, a gap of one
statement. Two limits: Glow Up still leaves one kind of line unsaved, and the
setup with both memories on, which also followed 85, ran with a flaw the page
describes and has not run again.

## Quick start

You need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/)
and one signed-in client: Claude Code or Codex. On macOS, `brew install uv`
installs uv.

```sh
git clone https://github.com/mgchi/glow-up.git
./glow-up/install --brief
~/.local/bin/glow-up project add my-project /path/to/project --brief
```

Replace `my-project` with a short name and `/path/to/project` with your
repository. Register only repositories you trust: Codex loads a trusted
repository's own settings, and those can run code.

Open a new session in that project and give it a normal task. In Codex,
approve the installed hooks in `/hooks` if asked. The first prompt prints
"Project context loaded for my-project. You're ready."

If your client hides hook messages, check from the project folder:

```sh
~/.local/bin/glow-up status --brief
```

The rest of this page assumes `~/.local/bin` is on your PATH.

## How it works

```text
Your prompt + local context
            |
        Lead agent <---- optional advice ---- Claude and Codex advisers
            |
   Edits and validation
            |
 Checkpoint with evidence
            |
   Local context store
```

1. When you send a prompt, a hook loads a small packet of relevant context and
   opens a run.
2. The lead agent does the work. With advisers on, it sends them a sanitized
   task, its draft answer and evidence, then waits a bounded time.
3. To keep a preference, decision or lesson, the lead saves a checkpoint with
   the evidence behind it.
4. When the turn ends, a hook screens the final answer. It closes a run that
   has nothing more to save, and otherwise asks the lead once to checkpoint
   and finish.

Try it by stating a preference in a session, for example "I prefer to reuse
this project's existing components." Then run `glow-up status` in the project:
the saved-memory count goes up, and the next session starts with the
preference in its context.

[Sessions and checkpoints](docs/sessions.md) covers the details.

## Advisers

New projects start with advisers off. Turn them on for a project:

```sh
glow-up project add my-project /path/to/project --advisers on
```

For one task, add a line reading `team: both` to your prompt, or `team: off`
to skip advice.

Adviser defaults are `claude-fable-5-2` and `gpt-6.3-astra` at maximum effort.
`claude-fable-5-2` needs Claude Code 2.1.290 or newer, and `gpt-6.3-astra` needs
Codex CLI 0.171.0 or newer. Each adviser runs through its own client, so advice
from both models needs both clients. Adviser calls can cost money. If an
adviser fails or runs past the wait, the lead finishes without it.

[Advisers](docs/advisers.md) covers models, waits and sharing repository files.

## Commands

| Command | What it does |
| --- | --- |
| `glow-up project add <name> <path>` | Register a project |
| `glow-up project list` | List registered projects |
| `glow-up status --brief` | Say whether this project's hooks have run |
| `glow-up status` | Report sources, saved memory and warnings |
| `glow-up memory list` | Show every saved entry |
| `glow-up forget --scope <scope> --key <key>` | Remove one saved entry |
| `glow-up adviser list` | Show adviser models, effort and client versions |
| `glow-up adviser test` | Make one small real call per adviser |
| `glow-up config show` | Show settings with their defaults and bounds |
| `glow-up privacy --cwd <repo>` | Check staged files for private context |
| `glow-up update` | Pull your clone and install it |
| `glow-up uninstall` | List what removing Glow Up would change. `--apply` removes it |
| `glow-up --version` | Print the release and the installed commit |

## Where things live

| Location | Purpose |
| --- | --- |
| `~/context/local/personal.md` | Personal context shared across projects |
| `~/context/workspaces/<name>/` | A registered project's context |
| `~/context/local/` | Saved memory (a local database) and temporary run files |
| `~/.config/agent-context/settings.json` | Settings and registrations |
| `~/.config/agent-context/backups/` | Backups of files the installer changed |
| `~/.local/share/agent-context/` | Installed runtime and Python environment |
| `~/.local/bin/glow-up` | The command. `agent-context` is the same command |

The folders keep the earlier name so an update never moves your files or asks
Codex to approve the hooks again.

## Privacy

- Context you load goes to the hosted model you use. Storing it on your
  computer does not make the model local.
- Advisers get a sanitized task, draft answer and evidence. They run without
  tools.
- The guard lowers the chance of an accidental leak. It cannot guarantee
  confidentiality, so review what leaves your computer.

[Privacy](docs/privacy.md) lists what the guard checks.
[SECURITY.md](SECURITY.md) explains how to report a vulnerability.

## Updating

```sh
glow-up update
```

This pulls your clone, lists the new commits and installs them. Restart your
agent sessions afterward. [Install and update](docs/install.md) covers installer
options, backups and moving to another computer.

## Uninstalling

```sh
glow-up uninstall
glow-up uninstall --apply
```

The first command lists what would change. `--apply` removes the hooks,
instruction sections, skills, commands and runtime, and backs up each file it
edits. Your settings, notes and saved memory stay.
[Install and update](docs/install.md) lists everything it keeps.

## More documentation

- [Sessions and checkpoints](docs/sessions.md)
- [Advisers](docs/advisers.md)
- [Settings](docs/settings.md)
- [Privacy](docs/privacy.md)
- [Install and update](docs/install.md)
- [Optional source refresh](docs/refresh.md)
- [Changelog](CHANGELOG.md)

## Common questions

- [How do I make Claude Code remember my preferences across sessions?](docs/remember-preferences.md)
- [How do I get a second opinion from Codex inside Claude Code?](docs/second-opinion.md)
- [Why does Codex keep asking me to trust this folder?](docs/codex-trust-prompt.md)
- [What does "Reached maximum number of turns" mean in Conductor?](docs/conductor-turn-limit.md)
- [How does Glow Up compare with other memory options?](docs/compare.md)

## Status

This is an early release. macOS is the tested platform. CI runs the checks on
macOS and Linux, and Windows is unsupported.

## Roadmap

- Run the carry-over test's `both` setup again, now that its sandbox hides
  the tester's own install.
- Save a rule worded as an instruction for a task, the one kind of line the
  carry-over test shows Glow Up still leaves unsaved.
- Measure what the tests leave out: Codex sessions and a larger set of notes.
- Linux: schedule the daily cleanup and run the quality test there.
- A clearer view of saved context and adviser results.
- More clients.

## Contributing

Start with [CONTRIBUTING.md](CONTRIBUTING.md). Ask questions in
[Discussions](https://github.com/mgchi/glow-up/discussions) and report bugs in
[Issues](https://github.com/mgchi/glow-up/issues/new/choose).

## License

[MIT](LICENSE).
