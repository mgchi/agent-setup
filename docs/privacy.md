# Privacy

Glow Up stores context on your computer and guards against accidental leaks.
It cannot make a hosted model private, and the guard is best effort. Review
what leaves your computer.

## What leaves your computer

- **To your lead model:** every packet a session loads.
- **To advisers:** a sanitized task, the draft answer and the evidence the
  lead chose. Repository files go only when you allow it. See
  [Advisers](advisers.md).
- **To connected services:** nothing, unless you turn on the
  [optional source refresh](refresh.md).

Your providers' retention and account policies apply to all of it.

## The disclosure guard

A hook checks every tool call before it runs. It refuses a call that would
carry text or files from your private context somewhere else. Private means
the context root and a project's `context_sources`, `privacy_roots` and topic
files: `topic_sources` and the top-level Markdown files in `topic_dirs`.
Every saved memory entry counts as private text too: its text and the line it
came from.

The guard knows private text by its words. A run of 24 words from a private
file or a saved entry is private wherever it appears, and so is an exact copy
of a private file. Anything a call sends is checked in full: the text of the
call, a file it attaches or uploads, and what a commit would take.

These stay allowed, because they keep private data on your computer:

- The file read, write and edit tools on a private file, when the call
  carries only the path and the content or edit. The text is still checked
  for credentials.
- `ls`, `cat`, `head -n`, `tail -n` and `grep` when every file named is
  private.
- `glow-up` commands that take private files.
- A patch that touches only private files.
- A bare `rm -- <files>`, or a deletion-only patch, for a run's own input
  files.

These are refused when they name a private file:

- A pipe, redirect, variable or command substitution.
- A parenthesis outside quotes, because zsh runs `=(command)`.
- A glob or a recursive delete.
- A patch that mixes private and public files.
- Deleting canonical context.
- A symlinked attachment.

So run a command that names a private file by itself, with nothing chained to
it.

The guard knows a private folder by the path you registered. On macOS the
same folder answers to other spellings, in another letter case or under
`/System/Volumes/Data`. A file named that way is known only by its words.
The guard reads a name that starts with `~` as your home folder, as a shell
does outside quotes. In quotes the same name is a folder called `~`, and the
guard does not read a file under it.

A commit or a push has 7 seconds to pass the guard, counted from the start of
the guard's process. Claude Code cuts off a hook that outlasts the hook's own
limit, 10 seconds as installed, and runs the call unchecked. So a commit or a
push the guard cannot check in time is refused with `guard-time-limit`. The 7
seconds cover the whole check: starting up, reading the call, and every wait
on Git or on Glow Up's own database. A commit runs out of time when it gives
the guard a lot to read: tens of megabytes of staged text, or a large file
named in the same call. Commit fewer files at a time, and name fewer or
smaller files in the call.

Any other call is not refused for time. The guard reads every file a call
names, a program run by its full path included, and keeps reading until it
answers or Claude Code cuts it off. So a call that names a file too large to
read within the hook's limit runs unchecked: a video, a large program, a long
log. On the Mac this was measured on, 20 MB of text took about 3 seconds to
read. 30 MB of bytes that are not text took 5 to 6 seconds with the Mac idle
and almost 9 with other work running, and 150 MB did not finish in 20. A
call's own text is read the same way. The slowest text known, a key word and
`=` repeated in unbroken runs up to the hook's input size, took 6 to 7.5
seconds there, so on a slower or busier computer that call runs unchecked
too.

The guard reads your private context on every call. If every commit is
refused for time, that context is too large to read in time: narrow
`privacy_roots`. On a busy computer a slow start counts against the 7 seconds
too, and the refusal itself can come a second or so late. The limit leaves 3
seconds for that. A guard that has not started at all by the hook's own limit
cannot refuse, and Claude Code runs that call unchecked. Until the guard has
read its input, nothing says whether the call is a commit. So a hook that has
not read its input 7 seconds after it started prints this refusal whatever
the call is. Telling what the call is takes a few hundredths of a second
more, so a call read in the last moment before the 7 seconds can get the
refusal too. Glow Up's prompt and session hooks run the same command, and one
of them in that state prints it in place of its own answer.

### Your own files that repeat private text

A file outside your private context can hold a run of private words. A note
you keep in a repository and also saved as a memory entry is one example. A
call that only opens such a file on your computer is checked for credentials
and symlinks, and the words already in the file are left alone:

- The file read, write and edit tools, when the call carries only the path,
  a line range, and the content or edit.
- A patch that only adds or updates files.
- `cat`, `head -n`, `tail -n`, `grep`, `ls` and `rm`, each run alone on files
  you name.
- `git add` and `git diff`, each run alone on files you name, with or without
  `git -C <directory>`. `git diff` may take `--cached` or `--staged`.

The text a call writes is still checked, so a write, an edit or a patch is
refused when its own text holds the private words. Every other call that
names the file gets the full check and is refused: a pipe, a redirect or a
chained command, an upload, a script or a formatter run on the file, and a
commit that stages the private words as new text.

Git can pass a file to a program your repository's Git settings name, such
as a clean filter or a diff driver. The guard does not read those settings,
for these two commands or for `git add -A` and a bare `git diff`, which name
no file and were always allowed.

### What a commit is checked against

A commit is checked from any folder of the repository, against everything
its call could put in it:

- What is staged, always. `--continue` after a stopped merge, rebase,
  cherry-pick, revert or `git am` commits what is staged, and gets this check.
  So does `git am --resolved`.
- The message file named with `-F` or `--file`, read from the folder Git runs
  in, which `-C` can set.
- Tracked files as they are on disk, when the commit stages on its own with
  `-a`, `--all` or named paths, or holds a word the guard does not know, such
  as a redirect to a file.
- New files as well, when another command runs before the commit in the same
  call, as in `git add -A && git commit`.

Text the last commit already holds is not new, so it stays allowed. Both are
read as Git stores them, so a file swapped with `git replace` is read as
itself. A submodule or a nested repository adds only the commit it is on, so
its files are not read. A plain file that stands where Git recorded a
submodule is read like any tracked file. A redirect such as `2>&1` or
`&>/dev/null` does not end the command, so options after it still count as
the commit's. A refusal from the files on disk starts with `unstaged-` and
names the form that takes only what is staged:
`git -C <repository> commit -F <message file>`. Stage the files you mean,
then run the commit by itself.

The files on disk are read whether the commit would take them or not. With
another command before the commit in the same call, one new file over 8 MB,
one new symlink, or more than 32 MB of new and changed files refuses the
call. Run the commit by itself to leave them out.

The guard refuses a commit or push when it cannot tell what the call would
take, and names the same form:

- A line that holds `git` and, after it, `commit` or `push`, where the guard
  reads no commit or push. `git log --grep commit` is one. A `--continue` step
  in the same call does not stand in for that commit or push.
- A line that holds `git` and, after it, `--continue` or `--resolved`, where
  the guard reads no commit, no push and no step that goes on after a stop.
  Another program's option counts, so `git status && turbo run lint --continue`
  is refused. Run the two as separate calls.
- A call that holds a commit or push and a line that ends in a backslash.
  Write each command on one line.
- A call that holds a commit or push and the word `cd`, `pushd`, `popd` or
  `chdir`, a `$`, a backquote, `GIT_`, `--git-dir` or `--work-tree`. The guard
  reads the whole call, so a commit message or a folder's name that holds one
  is refused too. Name the repository with `git -C` and put the message in a
  file. A step that goes on after a stop is held to the same rule, so
  `GIT_EDITOR=true git rebase --continue` is refused: run
  `git -C <repository> rebase --continue` by itself. If Git then waits for an
  editor, give the repository one that does nothing first, with
  `git -C <repository> config core.editor true`.
- A commit after a forced add, `git add -f`, in the same call. Git ignores
  the file, so only the check of what is staged can read it.
- A commit or push written right after an opening parenthesis or brace, as
  in `(git commit -am <message>)`, or in a call that holds `=(`, `<(` or `>(`.
- A commit or push in a repository whose `core.worktree` setting puts its
  files outside it.

The commit check runs for the shell tools the guard knows by name, among
them Claude Code's Bash and Monitor and Codex's shell and exec tools. It
reads every text of the call as a command, the description beside a command
included. A command given as a list of words is read as the one line it runs
as, and each word is read as a text of its own too, because a word can be a
script handed to a shell. So a word that holds `git` and then `commit` or
`push` is refused where the same command written as one line passes: a
commit message that quotes a command, or a folder named
`git-tools/push-service`. Put the message in a file. A command some other
tool runs gets the rest of the guard without the commit check.

The guard reads the files and what is staged before the call runs. It is a
check of ordinary commits, and a call can be written to get past it. These
are the ways known so far:

- What an earlier command in the same call changes: a file it creates or
  checks out from another branch, a stash it applies, or text it stages from
  another commit with `git restore --staged`, `git reset`, `git read-tree` or
  `git cherry-pick -n`.
- A file Git ignores, staged in the same call by anything but a plain
  `git add -f`: inside parentheses, through `sh -c`, or with
  `git update-index --add`.
- A commit Git builds from other commits or from patches, as
  `git cherry-pick`, `git merge` and `git am` do, `git am -r` after a stop,
  and a commit made inside a script, through a Git alias, or after a Git hook
  stages more.
- A file marked assume-unchanged, and a file taken out of the index that is
  still on disk. A commit of named paths takes both.
- A file Git stores in another form than it has on disk, through
  `working-tree-encoding` or a clean filter, until it is staged.
- A message file or a repository under a folder named `~`. In quotes or
  after `--file=` a shell leaves the `~` as it is, and the guard reads it as
  your home folder.
- A command written to hide the commit: `git` in capitals, a pattern in place
  of the program's name, a line break inside quotes or `$( )` before `commit`,
  an empty `${...}` or `$()` inside the word, or the word kept in a variable
  that an earlier line sets.
- A commit or push the guard cannot read beside one it does read: the word
  `commit` built by brace expansion, zsh's `=git`, a redirect written between
  `git` and `commit`, or a commit run through `sh -c`. A step that goes on
  after a stop stands in for another step the same way.
- A redirect written against a word, with no blank before it. The guard reads
  `-C <folder>>out` and `-F <file>>/dev/null` as one word each, so it checks a
  folder of that longer name, or reads no message file.
- A commit's own words written to mislead: an option built by brace
  expansion, as in `-m {<message>,-a}`, and a message file named right after
  `--trailer -F`.
- In a command given as a list of words: a message file whose own name reads
  as a commit or push, such as a file called `git push`, and a list a tool
  nests under another key than `command` or `cmd`.

Reading files from disk has a limit of 4 seconds, and a commit that needs
longer is refused the same way.

## Run inputs

Files the agent prepares for a review or a checkpoint belong in
`<context-root>/local/runs/<run-id>/task-inputs/`. The agent removes each one
after the run captures it.

## Checking commits

```sh
glow-up privacy --cwd /path/to/project
```

This checks the staged Git files for private context that the last commit
does not already hold. It needs no hook, and you can call it from an existing
pre-commit hook. It cannot read screenshots or judge rewritten prose, so
review public text yourself.

## A private repository for context

If you keep a context folder in a private GitHub repository, set the
project's `context_dir` to that folder and its `private_github_repository` to
the `owner/repository`. Run the commit or push from the folder's root. The
guard then checks the repository root, the single `origin` remote and every
push URL, and confirms through the `gh` CLI that the repository is private.
Only then may private context text go there. Credentials stay blocked. If
visibility is unknown or a remote changed, the guard refuses. Every other way
into the repository is refused with `private-repository-destination`: a
subfolder, a symlink to the folder, another spelling of its path, its `.git`
folder and a second working tree. From the root, a push that names another
remote or a URL is refused with `private-repository-push-arguments`. Register
the repository's root: when the folder you register is a subfolder of a
larger repository, every commit and push in that repository is refused.

`glow-up privacy` runs this check. A call an agent runs from that folder is
refused before it, with `private-path-egress`.

## Keep out of memory and out of this repository

- Credentials never belong in memory or in a prompt.
- Private context, transcripts, databases, backups and machine configuration
  never belong in a clone of this repository or in a bug report.
- Anyone who can read your files can read stored context. Protect your
  account, file permissions, backups and disk encryption.
