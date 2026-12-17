# How do I make Claude Code remember my preferences across sessions?

Claude Code already remembers part of this. Its auto memory saves notes for
each repository, and `~/.claude/CLAUDE.md` holds instructions you write. Glow
Up adds one store that every project loads, in Claude Code and in Codex.

## What Claude Code does by itself

- **Instruction files.** You write `~/.claude/CLAUDE.md` for every project and
  a `CLAUDE.md` in a repository for that project. Claude reads them at the
  start of each session.
- **Auto memory.** Claude writes its own notes about your corrections and
  preferences. It is on by default in local sessions. Each repository gets its
  own notes under `~/.claude/projects/<project>/memory/`, and the first 200
  lines or 25 KB of the index load when a session starts.

[Anthropic's memory guide](https://code.claude.com/docs/en/memory) covers
both. If you work in one repository with Claude Code alone, they may be all
you need.

## What Glow Up adds

- **Preferences follow you.** Personal preferences apply in every project.
  Each project keeps its own notes, and its Git worktrees share them.
- **Codex gets the same memory.** Claude Code and Codex load one store, so a
  preference you state in Claude Code is there in your next Codex session.
- **Entries carry evidence.** Each saved preference, decision or lesson
  records what it rests on. A decision or lesson is removed after 180 days at
  most.
- **A disclosure guard.** Hooks refuse tool calls that would carry your
  private context somewhere else. The guard is best effort.

In the [carry-over test](../evals/README.md), a later session followed 42 of
72 statements with Claude Code's memory alone and 61 with Glow Up installed
as well. The page also lists the statements where Glow Up did worse.

## Set it up

You need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/)
and a signed-in Claude Code.

```sh
git clone https://github.com/mgchi/glow-up.git
./glow-up/install --brief
~/.local/bin/glow-up project add my-project /path/to/project --brief
```

Open a new session in the project and state a preference, for example "I
prefer to reuse this project's existing components." Then check from the
project folder:

```sh
~/.local/bin/glow-up status
```

The saved-memory count goes up, and your next session starts with the
preference in its context.

## Related

- [Sessions and checkpoints](sessions.md) explains what gets saved and when.
- [How Glow Up compares with other memory options](compare.md)
