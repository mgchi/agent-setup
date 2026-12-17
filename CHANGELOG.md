# Changelog

Each release lists what changed for someone who uses Glow Up. `glow-up --version` prints the release you have installed.

## 0.3.3 (2026-12-17)

### Changed

- What the disclosure guard blocks changed: it refuses less for your own files. A file outside your private context that repeats 24 words from a private file or a saved memory entry used to be refused by name, even for a plain read. A call that only opens such a file on your computer now gets the credential and symlink checks alone. That covers the read, write and edit tools, a patch that only adds or updates files, and `cat`, `head -n`, `tail -n`, `grep`, `ls`, `rm`, `git add` or `git diff` run alone on files you name.
- Anything a call sends keeps the full check. An upload, a pipe, a redirect, a chained command, a write or edit whose own text holds the private words, and a commit that stages them as new text are refused as before.
- `git add` and `git diff` can pass a named file to a filter or diff program your repository's Git settings name, as `git add -A` and a bare `git diff` already could. The guard does not read Git settings.
- `docs/privacy.md` now says that every saved memory entry counts as private text, and lists the calls above.

### Fixed

- A command with a parenthesis outside quotes no longer counts as a plain command on private files. zsh runs `=(command)` and the code in a glob qualifier, so such a command could send a private file while the guard read it as a local `cat`, `ls` or `grep`. A parenthesis inside quotes is unaffected.

## 0.3.2 (2026-12-17)

### Changed

- A session can keep a line that has no standing word, such as "Any shell scripts we write go in the tools/ folder." It is saved for the project you said it in, as you wrote it. A folder that is not a registered project keeps only a line that says it is standing or decided.
- In a memory entry, `scope` and `text` can be left out. The entry then belongs to the session's project and holds your line as written.
- A line that says it is standing or decided can be saved as a preference or as a decision.
- Each turn's receipt tells the session that a preference, rule, convention or fact for later sessions is worth keeping.

### Added

- `glow-up memory list` prints every saved entry with its scope, key, text and the line it came from. `glow-up forget --scope <scope> --key <key>` removes one.
- The carry-over test counts anything a second session saves from its own task, runs four one-task requests that have no standing word, and fails its self-test when a file the installer writes already holds a test statement. A fifth set of six statements was worded after this release's save rules were final.

### Fixed

- A turn that stops more than once, for example while a background job runs, can still save an entry. The first stop used to close the run for good.
- A refused checkpoint prints the rule it broke in more cases.
- A refused `git commit` or `git push` names the command form the guard can check. What the guard blocks is unchanged.
- A receipt names the workflow skill by the full path of its own install. It named `~`, which points at another copy when Glow Up is installed under `--home`.
- The eval sandbox hides a Glow Up install in your own home from every test session. In the carry-over test's `both` setup, sessions had opened the tester's installed copy, so the eval page marks that setup's results in this release and the last.
- An eval report leaves out a setup the run did not include. It used to print that setup as one that followed nothing.

## 0.3.1 (2026-12-16)

### Fixed

- A session can now save what you tell it. When your prompt states a standing preference or a decision, the session is handed the file to fill in, and a refused save names the field or the rule to fix. Until now no session was shown that format.
- A later session gets your saved preferences and facts first, as your own lines. They used to arrive under a note that called them untrusted background, and sessions often ignored them. A saved line still never grants permission for an action.
- "Remember that the staging database is read-only" saves a fact for its project. It used to be refused.
- A standing word may sit anywhere in your line, as in "For branch names, always use the mg/ prefix." The session is offered the entry for the project and skips a line that is about one task.
- A decision may name the team or sit in the middle of a line, as in "Note for the record: the team decided releases go out on Thursdays."
- A saved decision loads when your request uses another form of its word, such as "release" for "releases".
- `glow-up finish` on a run that saved nothing says so in one line.
- An install made with `./install --home` accepts its own save command. The privacy guard used to refuse it.

### Added

- A carry-over test under `evals/` tells one session a preference, a decision or a fact, then checks that a fresh session follows it, with Claude Code's own memory as a baseline. `evals/README.md` has the method, the latest result and where Glow Up did worse.
- The README shows one trial of that test as an animation.

## 0.3.0 (2026-12-16)

### Added

- `glow-up uninstall` lists what removing Glow Up would change, and `--apply` removes it. Your settings, notes and saved memory stay.
- A quality test under `evals/` runs 17 made-up tasks with and without Glow Up and scores every session with fixed checks. `evals/README.md` has the method and the latest result.

### Fixed

- A project note already loaded in full is no longer quoted a second time or marked as cut, and it no longer takes the place of a matching topic file.

### Removed

- The undocumented `remember` command, a second name for `checkpoint`.

## 0.2.0 (2026-12-16)

The project is now named Glow Up. The command is `glow-up`, and `agent-context` still works. The repository moved to `github.com/mgchi/glow-up`, and the old address forwards to it.

### Added

- `glow-up update` pulls your clone and installs it in one step.
- `glow-up --version` prints the release and the installed commit.
- Registering a project saves it as trusted in Codex, so a session there skips the "Trust this folder?" screen.
- In a Conductor chat, a long Claude Code turn hands off to a fresh turn before the turn cap ends it.
- New projects start with context only. `--advisers on` turns advice on for a project, and a `team:` line turns it on for one task.
- Each project can set its own adviser models and effort. Adviser waits are bounded and can resume, and `glow-up adviser stats` counts late replies.
- `glow-up config show`, `set` and `reset` read and change operating settings, with every value checked against its bounds.
- A review can include committed files you select with `--repo-file`.
- `glow-up migrate` removes an older workflow's hooks and instruction sections, with backups and a restore.
- Local adapters let the agent run a pinned helper script you already trust.
- The optional source refresh reports its health in `glow-up status`, catches up on missed days in bounded steps, and keeps earlier notes when a source fails.
- Pages under `docs/` answer four common questions and compare Glow Up with other memory options.

### Changed

- Adviser defaults are `claude-fable-5-2` and `gpt-6.3-astra`. A new installation follows later defaults on update.
- A turn with nothing to save needs no command: the stop hook closes its run. Background task notices open no run.
- The README is shorter, and the reference moved to pages under `docs/`.

### Fixed

- Prompt lines after an unclosed tag are kept.
- A file named in written text is no longer treated as an attachment.
- An oversize digest file is trimmed in one bounded pass, and only as far as needed.
- A new session's briefing is sent once.
- Retired topic files leave automatic retrieval.

## 0.1.0 (2026-10-23)

First public release.
