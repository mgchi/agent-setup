# Install and update

## What the installer does

`./install` needs [uv](https://docs.astral.sh/uv/getting-started/installation/).
It creates a Python 3.14 environment with pinned dependencies, then writes:

- The runtime, under `~/.local/share/agent-context/`.
- Two commands in `~/.local/bin/`: `glow-up`, and `agent-context` for hooks and
  earlier setups.
- The settings file, `~/.config/agent-context/settings.json`.
- Hooks for session start, prompts, tool use and stop, in your user-level
  Claude Code and Codex configuration. In the Codex configuration it also
  turns hooks on and saves trust for registered projects.
- One managed section in each global instruction file: `~/.claude/CLAUDE.md`,
  `~/.codex/AGENTS.md` and `~/.agents/AGENTS.md`.
- Two skills, `context-workflow` and `project-context`, under
  `~/.claude/skills/`, with links under `~/.agents/skills/`.
- Starter context and refresh templates, only where none exist, and the
  refresh script `refresh.sh`.
- On macOS, a cleanup job that runs at login and at 04:15.

It keeps your other hooks, settings and lead model choices. It backs up the
settings, hook and instruction files it changes, and a second run leaves them
unchanged. Each run also clears expired memory and old run folders. That
cleanup has no backup.

| Option | Effect |
| --- | --- |
| `--brief` | Print the next step and any notices. A terminal gets this format automatically |
| `--home PATH` | Install into an isolated folder and skip the macOS cleanup job |
| `--no-activate` | Skip the macOS cleanup job in a normal installation |
| `--seed FILE` | Import starting preferences from a local file |

To try Glow Up without touching your real setup, install with `--home`.

## Codex

Registering a project saves it as trusted in Codex, for the repository, its
Git worktrees and its subfolders. Codex then starts work there without its
"Trust this folder?" screen. A folder you marked untrusted in Codex stays
untrusted. If the setting cannot be saved safely, the command prints the line
to add to `~/.codex/config.toml`.

Codex asks you to approve the installed hooks once, in `/hooks`. Codex can
also stop at start on its update notice. Setting
`check_for_update_on_startup = false` in `~/.codex/config.toml` turns that
off.

## Updating

```sh
glow-up update
```

This pulls the clone you installed from, fast-forward only, lists the new
commits and runs `./install`. Sessions run the installed copy, so a pull alone
changes nothing until you install. To review changes first, run the steps
yourself:

```sh
cd /path/to/glow-up
git pull --ff-only
./install
```

Restart your agent sessions afterward. If you move or rename the clone, run
`./install` from its new location so `glow-up update` can find it.

## Backups and recovery

The installer validates its configuration writes and rolls them back if one
fails. Dependency installation runs first and is outside that rollback, and
so is the cleanup of expired memory and old run folders.

Backups and their manifests live under `~/.config/agent-context/backups/`.
To undo a change, copy the file you want back from the matching backup after
checking its path.

## Uninstalling

```sh
glow-up uninstall
glow-up uninstall --apply
```

The first command lists what would change and changes nothing. `--apply`:

- Removes the Glow Up hooks from your Claude Code and Codex configuration and
  the managed section from each global instruction file. Your other hooks and
  text stay, and each edited file is backed up first.
- Stops and removes the macOS cleanup job.
- Removes the two skills, their links, the refresh script, both commands and
  the runtime. A `project-context` skill you edited stays.

It keeps your settings and backups under `~/.config/agent-context/`, your
context folder with its notes and saved memory, the refresh folder, and the
Codex settings that turn hooks on and trust your projects. Delete those by
hand if you want them gone. Remove any schedule you set up for `refresh.sh`
yourself.

Restart your agent sessions afterward. If a run stops partway, fix what it
names and run it again. If the command itself is already gone, run `./install`
from your clone first.

## Another computer

Clone the repository, install, sign in to your clients and register that
computer's project paths. Private context moves separately, through an
encrypted transfer you control. Nothing syncs between computers
automatically.

Before you copy `state.sqlite3`, stop your agent sessions, or use SQLite's
backup command to get a consistent copy. Leave out temporary runs, captures,
transcripts, logs and machine configuration. Check source links and local
paths at the destination.

## Replacing an older workflow

If you already manage hooks or instruction sections of your own, rehearse
with `--home` first. The installer alone never removes hooks it does not own.
To remove your old ones, describe them in a migration manifest:

```json
{
  "version": 1,
  "hook_files": [{
    "path": "/absolute/private/client-hooks.json",
    "expected_sha256": "<SHA-256 of the current file>",
    "commands": ["exact obsolete command"]
  }],
  "instruction_files": [{
    "path": "/absolute/private/AGENTS.md",
    "expected_sha256": "<SHA-256 of the current file>",
    "sections": ["old-managed-section"]
  }],
  "toml_sections": []
}
```

A hook file must be a `.json` file, and an instruction file must be named
`AGENTS.md` or `CLAUDE.md`. A `toml_sections` entry names a `.toml` file with
`path`, `expected_sha256`, `table` (it must start with `"prompts"`), `key`
(for example `"general"`) and `sections`.

```sh
glow-up migrate /private/path/migration.json
glow-up migrate /private/path/migration.json --apply --backup-root /private/path/backups
glow-up migrate --restore /private/path/backups/migration-ID/migration.json
```

The first command previews. `--apply` removes exactly the listed entries and
writes backups, and running it twice changes nothing more. `--restore` refuses
to overwrite a file edited since. Anything the manifest does not list is left
alone.

On an upgrade, the installer also removes its own old prompt block from
Conductor's legacy settings file, and only when that block still matches the
template it installed. It backs the file up first.
