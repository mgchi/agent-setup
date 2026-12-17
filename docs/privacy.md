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
call, a file it attaches or uploads, and what a commit or push has staged.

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
visibility is unknown or a remote changed, the guard refuses.

## Keep out of memory and out of this repository

- Credentials never belong in memory or in a prompt.
- Private context, transcripts, databases, backups and machine configuration
  never belong in a clone of this repository or in a bug report.
- Anyone who can read your files can read stored context. Protect your
  account, file permissions, backups and disk encryption.
