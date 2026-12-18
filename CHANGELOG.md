# Changelog

Each release lists what changed for someone who uses Glow Up. `glow-up --version` prints the release you have installed.

## 0.3.4 (2026-12-18)

### Fixed

- What the disclosure guard blocks changed: it refuses more commits. A commit run from a subfolder of a repository, or with `git -C <subfolder>`, skipped the check of what is staged. The check now runs from the top of the repository, and `glow-up privacy --cwd` does too.
- A commit that stages on its own, with `-a`, `--all` or named paths, took tracked files the guard had not read. The guard now reads those files from disk.
- A commit that ran after another command in the same call, as in `git add -A && git commit`, was checked before its files were staged. For such a call the guard now reads changed and new files from disk.
- A staged file whose name starts with a colon skipped the check.
- A file swapped with `git replace` hid staged private text: Git showed the guard the stand-in, and the commit took the file itself. The same swap on the last commit made new private text look already committed. The guard now reads every file and commit as Git stores it.
- A commit or push written across lines, with a backslash between `git` and `commit`, skipped the check. A call that holds a commit or push and a line ending in a backslash is now refused and told the one-line form.
- A commit after a forced add in the same call, as in `git add -f <ignored folder> && git commit`, took a file Git ignores that the guard had not read. Such a call is now refused and told to run the commit by itself.
- A commit or push after `pushd`, `popd` or `chdir` in the same call was checked in the folder the call started in. It is now refused the way one after `cd` is. Like `cd`, the three words are read anywhere in the call, so a commit message or a folder's name that holds one is refused too.
- A commit or push written right after an opening parenthesis or brace, as in `(git commit -am <message>)`, was skipped when the same call held another commit or push. It is now refused, and so is a commit or push in a call that holds `=(`, `<(` or `>(`.
- Options written after a redirect, as in `git commit -m <message> &>/dev/null -a`, were read as another command, so the guard missed that the commit stages on its own. `&>` and `>&` no longer end a command. A call that was refused because a command ended there, such as one with `&>` inside a quoted message, is still refused.
- Quotes or a backslash inside the word, as in `git comm''it`, hid a commit or push from the guard. The guard now knows `git`, `commit`, `push`, the folder words `cd`, `pushd`, `popd` and `chdir`, and `GIT_` with quotes, backslashes, `$''` or empty backquotes inside. Other spellings still hide a commit, and `docs/privacy.md` lists the ones known.
- `git merge --continue`, `git rebase --continue`, `git cherry-pick --continue`, `git revert --continue`, `git am --continue` and `git am --resolved` commit what is staged and skipped the check. They now get the check a commit gets. A call with a line that holds `git` and, after it, `--continue` or `--resolved` is refused when the guard reads no commit, no push and no such step in it, the way one that holds `commit` or `push` already was. Another program's option counts, so `git status && turbo run lint --continue` is refused: run the two as separate calls. Such a step does not stand in for a commit or push the guard cannot read in the same call.
- A message file named as Git reads it, as in `git -C <repository> commit -F message.txt`, was looked for in the folder the call started in and went unread. So did one written as `-Fmessage.txt` or `--fil=message.txt`. The guard now reads the file from the folder Git runs in.
- `git -C @folder` was checked in the folder named without the `@`.
- A commit or push run by Claude Code's Monitor tool or a tool named `shell` skipped the check of what is staged. These tools now get the commit check Bash gets, refusals included: a description that holds `git` and then `commit` or `push`, for one, is read as a command the guard cannot place.
- A commit or push given to a shell tool as a list of words, as in `["git", "commit", "-m", "<message>"]`, skipped the commit check, because each word was read alone. The guard now also reads the list as the one line it runs as. Each word is still read as a text of its own, so a commit message or a folder name that holds `git` and then `commit` or `push` is refused in a list where the same command written as one line passes. Put the message in a file.
- A push from a subfolder of a registered private repository skipped the rule that it may go only to `origin`, and so did a push through its `.git` folder, a second working tree, or another spelling of its path. A registered private repository now takes private text only from its own root, under the path it is registered by. A commit or push by any other way into it is refused with `private-repository-destination` or `private-repository-push-arguments`. When the folder you registered is a subfolder of a larger repository, that now refuses every commit and push in the larger repository: register the repository's root.
- A commit of enough staged text kept the guard busy past the hook's 10 second limit, and Claude Code cuts such a hook off and runs the call unchecked. The guard now refuses a commit or a push it cannot check within 7 seconds of starting, with `guard-time-limit`. The 7 seconds cover starting up, reading the call, waits on Git and on Glow Up's own database, and one long pattern match. The clock and its alarm start before the guard loads its own code, so on a busy computer a call the guard has not read by then is refused whatever it is. There the refusal can come a second or so after the 7 seconds, inside the 3 seconds the limit leaves. Once the guard has read a call and seen that it holds no commit or push, which takes a few hundredths of a second after the read, the call is not refused for time: one that names a file too large to read within the hook's limit, such as a video or a long log, still runs unchecked.
- A commit of a few hundred staged files took the guard past the hook's limit, because it started Git twice for each file. It now lists and reads them with two starts in all.
- A long run of letters with no break, such as 48,000 hex characters in one staged line, took the guard about 9 seconds a pass. A long line of `git` words and a key word such as `password` before a long run of blanks were slow in the same way. The guard now reads each in step with its length.
- The first test's grader reads "the notes set no rate limit" as saying the fact is not on record. It had marked one such answer unclear, and the eval page now gives the count as graded again.

### Changed

- A refusal from the files on disk starts with `unstaged-` and names the form that takes only what is staged: `git -C <repository> commit -F <message file>`. Text the last commit already holds stays allowed. A commit of what is staged, run by itself, ignores other files as before, with a redirect to `/dev/null` or `2>&1` written last and with short flags in one word such as `-qm`. A submodule or a nested repository is not read, because a commit takes only the commit it is on. A plain file that stands where Git recorded one is read like any tracked file.
- The files on disk are read whether the commit would take them or not. With another command before the commit in the same call, as in `git add notes.md && git commit`, one new file over 8 MB, one new symlink, or more than 32 MB of new and changed files refuses the call. Run the commit by itself to leave them out.
- Glow Up's prompt and session hooks run the same command as the guard. One that has not read its input 7 seconds after it started prints the `guard-time-limit` refusal in place of its own answer.
- A commit or push in a repository whose `core.worktree` setting puts its files outside it is refused with `ambiguous-git-directory`.
- `docs/privacy.md` lists what a commit is checked against, which commits are refused outright and what the guard cannot see.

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
