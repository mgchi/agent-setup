# Settings

Settings live in `~/.config/agent-context/settings.json`. The file is private:
it holds your paths and project registrations.

## Operating settings

```sh
glow-up config show                        # every operating setting, its default and bounds
glow-up config show --project my-project   # plus that project's adviser choices
glow-up config show adviser_wait
glow-up config set adviser_wait 60
glow-up config reset adviser_wait
```

`config set` checks the value against its bounds and replaces the file in one
step. Adviser models and effort use `glow-up adviser set`. See
[Advisers](advisers.md).

| Key | Default | Meaning |
| --- | --- | --- |
| `packet_chars` | 8000 | Largest context packet, in characters (2,000 to 24,000). Claude Code shows up to 10,000 inline and saves a larger packet to a file with a preview |
| `capture_days` | 7 | Days to keep each run's prompt and final answer |
| `run_days` | 14 | Days to keep run folders |
| `max_runs` | 32 | Most runs kept |
| `max_memory` | 48 | Most memory entries kept |
| `max_capture` | 80 | Most captures kept |
| `max_local_bytes` | 268435456 | Local storage budget in bytes (256 MiB) |
| `max_database_bytes` | 8388608 | Memory database budget in bytes (8 MiB) |
| `call_timeout` | 480 | Seconds one adviser call may take |
| `idle_timeout` | 180 | Seconds an adviser may go without output |
| `provider_wait` | 20 | Seconds to wait for a free adviser slot |
| `adviser_wait` | 50 | Seconds the lead waits for advice |
| `adviser_test_timeout` | 180 | Seconds one `adviser test` call may take |
| `adviser_test_idle_timeout` | 120 | Seconds an `adviser test` call may go without output |
| `adviser_concurrency.<provider>` | 1 | Calls at once for `claude` or `codex`, up to 4 |
| `adviser_cooldowns.<kind>` | account-policy 86400, auth 86400, unavailable 21600, quota 3600, transient 300, timeout 300, default 300 | Seconds to skip a provider after that kind of failure |
| `lesson_topics.<scope>.<key>` | none | 1 to 32 lowercase topic words. See below |

### Source refresh

These apply only if you turn on the [optional source refresh](refresh.md).

| Key | Default | Meaning |
| --- | --- | --- |
| `refresh.enabled` | false | Turn source refresh on |
| `refresh.project` | none | The registered project that receives the digest |
| `refresh.github_repo` | none | `owner/repository` to read from GitHub |
| `refresh.github_user` | none | GitHub user whose work to follow |
| `refresh.github_inventory_limit` | 2000 | Most open pull requests to list |
| `refresh.model` | sonnet | Model for the refresh and its gatherers |
| `refresh.stale_after_hours` | 26 | Hours before `status` warns that the digest is old |
| `refresh.bootstrap_days` | 14 | How many days back the first run starts |
| `refresh.max_window_days` | 7 | Most days of history one run reads per source, the first run included |
| `refresh.bootstrap_budget_usd` | 40 | Spend cap for the first run, in US dollars |
| `refresh.incremental_budget_usd` | 10 | Spend cap for each later run, in US dollars |
| `refresh.bootstrap_timeout` | 5400 | Seconds the first run may take |
| `refresh.incremental_timeout` | 2400 | Seconds each later run may take |
| `refresh.meeting_days` | 90 | Days to keep meeting notes |
| `refresh.meeting_count` | 160 | Most meeting notes kept |
| `refresh.sources.<name>.enabled` | true | Use this source: `slack`, `linear`, `notion`, `granola` or `github` |
| `refresh.sources.<name>.mcp_server` | slack, linear-server, notion, granola | MCP server name for the source. GitHub uses the `gh` CLI |

## Lessons that load only on their topic

A saved preference competes for space in every packet. A lesson or decision
loads when the request shares a word with it. To choose a lesson's words
yourself, give it topic words:

```sh
glow-up config set lesson_topics.personal.gauge-care '["gauge","calibration"]'
glow-up config reset lesson_topics.personal.gauge-care
```

The personal lesson keyed `gauge-care` now loads only when the request
contains one of those words. Use a project name in place of `personal` for a
project's lesson.

To load an entry without a word match, add its key to `core_memory_keys` in
the settings file. It still shares the packet's 12 memory entries with the
rest, and it leaves after its `review_after` date.

## Project fields

Edit these on a project's entry in the settings file. Paths must be absolute,
and symlinks are rejected.

| Field | Meaning |
| --- | --- |
| `context_sources` | Files to load as the project's standing brief. They stay where they are, and Glow Up never rewrites them |
| `topic_sources`, `topic_dirs` | Topic files, or folders whose top-level Markdown files are searched, 300 files per folder at most. At most two matching excerpts enter a packet |
| `context_dir` | An existing folder inside the context root to use in place of `workspaces/<name>` |
| `privacy_roots` | Extra folders the disclosure guard treats as private |
| `source_max_age_days` | A source path mapped to its oldest allowed age in days. `status` warns past it. This measures file age only |
| `knowledge_revision` | The Git revision your notes were last checked against. A different checkout shows a warning |
| `private_github_repository` | The private `owner/repository` allowed to hold this context. See [Privacy](privacy.md) |
| `adviser_access` | `none` or `selected-files`. See [Advisers](advisers.md) |
| `collaboration` | `advisory` or `exchange`. See [Advisers](advisers.md) |

To retire a topic file without deleting it, add a line reading
`Context-Status: historical`, `superseded` or `archived`. It stays on disk and
leaves automatic retrieval.

## Other fields

| Field | Meaning |
| --- | --- |
| `context_root` | Where context lives. `~/context` by default |
| `orchestration_exclusions` | Git directories of repositories that run their own workflow. Hooks open no runs there and no advisers run. Personal context and the guard still apply, and a manual `glow-up begin` still works |
| `instruction_sources` | Output filename mapped to a source file, for `glow-up privacy --instruction-copies <folder>`. The command exports only the listed files, with credentials redacted. The folder must be new and under the context root's `local` folder. Sources are Markdown files outside private context, 12 at most |
| `local_adapters` | Helper scripts a project already trusts. See below |

`config show` prints the operating settings only. The fields in these two
tables stay in the settings file.

### Local adapters

An adapter lets the agent run an existing update script for your canonical
notes. Register it under `local_adapters` with a registered `project`, the
absolute path of a standalone Python `script`, its `sha256` and the allowed
`verbs`. Then run it from that project:

```sh
glow-up adapter <name> <verb> <arguments...>
```

Glow Up checks the project, the verb and the script's hash, then runs the
script with a two-minute timeout. A changed script needs a new hash. An adapter
is trusted code with your permissions and has no sandbox, so review it before
you register it.

## What `status` reports

`glow-up status` prints source ages, sources left out of the packet, freshness
warnings, memory counts by kind, entries due for review, kept runs and
checkpoints, the installed revision and any runtime file that differs from the
installed copy. Run counts cover the runs still on disk.
