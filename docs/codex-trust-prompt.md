# Why does Codex keep asking me to trust this folder?

Codex asks when it has no saved trust decision for the folder you opened. Save
a decision for the repository in `~/.codex/config.toml` ahead of time and
Codex starts work there without the question, in every worktree and subfolder.

## Why it asks

A repository can carry its own `.codex/` settings, hooks and rules, and those
can run code. Codex loads them only for a project you trust, so it stops at a
"Trust this folder?" screen until a decision is saved.

In a Git repository, Codex saves your answer for the main checkout, which
covers its worktrees and subfolders. The question still comes back when:

- You open a repository Codex has no decision for.
- You work outside a Git repository, where an answer covers that one folder.
- A session started for you, by an app or a script, lands in a new repository.
  It waits on the screen until you come back.

## Fix it by hand

Save the decision before the first session. Add the repository's main checkout
to `~/.codex/config.toml`. The main checkout is the folder that holds the real
`.git` directory.

```toml
[projects."/path/to/repository"]
trust_level = "trusted"
```

Codex looks a folder up by its own path, then by its main checkout. One entry
for the main checkout covers every worktree and subfolder. OpenAI's
[configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)
lists the setting as `projects.<path>.trust_level`.

Trust only repositories you would run code from.

## Let Glow Up save it

Registering a project saves the decision for you:

```sh
glow-up project add my-project /path/to/repository --brief
```

- It saves the repository and its main checkout as trusted.
- A folder you marked untrusted in Codex stays untrusted.
- A decision Codex already holds is never changed.
- If the setting cannot be saved safely, the command prints the line to add.

## Other reasons Codex stops at start

- **Hooks.** Codex asks you to approve new hooks once, in `/hooks`.
- **The update notice.** Setting `check_for_update_on_startup = false` in
  `~/.codex/config.toml` turns it off.

[Install and update](install.md) covers the rest of the Codex setup.
