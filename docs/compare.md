# How does Glow Up compare with other memory options for coding agents?

Claude Code and Codex each ship their own memory, and each one stays inside
its client. Glow Up keeps one small store that both clients load, and adds a
second-opinion review and a disclosure guard. Tools such as claude-mem and
Basic Memory record much more and run a service to do it.

Checked on 2026-12-16. Sources are at the end.

## At a glance

| Option | What gets saved | Where it lives | Works in | License and price |
| --- | --- | --- | --- | --- |
| Claude Code, built in | Instruction files you write, and auto memory: notes Claude writes about your corrections and preferences for each repository | Markdown under `~/.claude/` and in the repository | Claude Code | Included |
| Codex, built in | `AGENTS.md` files you write, and local memories Codex builds in the background from earlier chats (off by default) | Files under `~/.codex/` and in the repository | Codex | Included |
| Glow Up | Preferences you state, decisions you accept and lessons the agent verified, each with its evidence | A local database and Markdown notes under `~/context/` | Claude Code and Codex, one shared store | Free, MIT |
| claude-mem | Observations of what the agent does in each session, compressed by a second agent | `~/.claude-mem` on your computer, with optional cloud sync | Claude Code, Codex, Cursor, OpenCode and 11 more agents | Free, Apache-2.0. Cloud sync is $12 a month |
| Basic Memory | Notes that you and the AI both write, linked into a knowledge graph | Markdown files on your disk, with an optional cloud | Any MCP client, including Claude Code, Codex and Cursor | Free, AGPL-3.0. Cloud from $19 a month |
| Mem0 | Facts a model extracts from conversations | Where you run it: a library in your app, a self-hosted server or Mem0's cloud | Apps and agents you build with its SDK | Free, Apache-2.0. Hosted platform available |

## What differs in practice

- **How much is saved.** claude-mem records sessions broadly and lets the
  agent search them later. Glow Up saves a few entries that someone stated or
  verified, and caps how long they stay. Broad capture finds things nobody
  thought to save. A small store is easier to read and correct.
- **Who can read it.** Built-in memory belongs to one client. Glow Up,
  claude-mem and Basic Memory serve several clients from one place.
- **What decides a save.** Claude Code's memory lets the model judge what to
  keep. Glow Up lets the session keep a line you wrote: one that says it is
  standing or decided can apply to every project, and any other stays in its
  project in your words. In Glow Up's [carry-over test](../evals/README.md),
  Claude Code's memory saved nothing for four of six reply-format
  preferences, and Glow Up on its own saved nothing for one rule worded as
  an instruction for a task.
- **What runs.** The built-in options need nothing extra. Glow Up installs
  hooks and a command. Nothing stays running between sessions, apart from a
  daily cleanup job on macOS. claude-mem runs a local worker with a web page,
  and calls a model to compress what it records. Basic Memory runs an MCP
  server. Mem0 needs a language model and an embedding model.
- **What else comes with it.** Glow Up also asks Claude or Codex to review a
  draft answer, and checks tool calls for private context. claude-mem has a
  web view of past work and optional team sharing. Basic Memory works with
  Obsidian on the same files.
- **Maturity.** claude-mem, Mem0 and Basic Memory have many more users and
  ship updates often. Glow Up is an early release, tested on macOS.

## Which one fits

- **Claude Code alone, in a few repositories:** start with the built-in memory.
  There is nothing to install.
- **A record of everything your agents did, searchable later:** claude-mem.
- **Notes you also read and edit by hand:** Basic Memory.
- **Memory inside an app you are building:** Mem0.
- **Claude Code and Codex together, with a short list of preferences and
  decisions both should follow, plus a review from the other model:** Glow Up.

These combine. Glow Up leaves the built-in memory files alone and adds its own
section to the global instruction files.

## Is this a fair comparison?

- The rows for other projects come from their READMEs and official
  documentation on the date above. We did not install or measure them.
- Nothing here ranks answer quality. No test compares all of these tools on
  the same tasks. Glow Up's own [tests](../evals/README.md) compare it with
  plain Claude Code, with hand-written files and with Claude Code's built-in
  memory only.
- The projects solve different problems, so a row can make one look thin
  where it chose to do less.
- Glow Up is newer and has far fewer users than every other row.

Found a mistake? Open an
[issue](https://github.com/mgchi/glow-up/issues/new/choose) and we will fix
the page.

## Sources

- Claude Code: [How Claude remembers your project](https://code.claude.com/docs/en/memory)
- Codex: [Custom instructions with AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md)
  and [Memories](https://learn.chatgpt.com/docs/customization/memories)
- [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem), about
  123,000 stars
- [basicmachines-co/basic-memory](https://github.com/basicmachines-co/basic-memory),
  about 5,000 stars
- [mem0ai/mem0](https://github.com/mem0ai/mem0), about 71,000 stars
