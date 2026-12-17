# Optional source refresh

Source refresh builds a private digest of recent activity for one project,
from Slack, Linear, Notion, Granola and GitHub. It is off by default. It runs
on Claude Code, uses the model named in `refresh.model` and has a spend cap
for each run.

The refresh is built to read only. It can use any tool in its allow list, so
list read tools only. Installing Glow Up never sends a message or changes
anything in a connected service.

## Turning it on

1. Edit the templates in the refresh folder, `~/.context-refresh/` by default,
   so they say what to gather.
2. Pick the project that gets the digest and the sources to read:

   ```sh
   glow-up config set refresh.project my-project
   glow-up config set refresh.sources.slack.enabled false
   glow-up config set refresh.github_repo owner/repository
   glow-up config set refresh.github_user your-login
   ```

3. Give each selected source read access. Slack, Linear, Notion and Granola
   use MCP servers already registered in Claude Code. GitHub uses the signed-in
   `gh` CLI. List the read tools you allow in `refresh.permissions` in the
   settings file, as `allow` and `deny` lists, or in the refresh folder's own
   `settings.json`.
4. Turn it on and run it:

   ```sh
   glow-up config set refresh.enabled true
   ~/.context-refresh/refresh.sh
   ```

5. Schedule `~/.context-refresh/refresh.sh` yourself. The daily cleanup job is
   separate and does not run the refresh.

A source you turn off needs no credentials. A missing connector or permission
shows up as unavailable. [Settings](settings.md) lists every `refresh` key
with its default.

## What a run does

- The first run starts `refresh.bootstrap_days` back. Each run reads at most
  `refresh.max_window_days` per source, oldest first, so run it again to catch
  up sooner.
- A source that finishes publishes dated notes in `source-updates/`.
- If a source fails or hits a limit, its earlier notes and the earlier
  combined digest are kept. The combined digest is rebuilt once every enabled
  source has caught up.
- The runner dates the notes it verified and protects the pinned section of
  `sources.md` from model edits.

## Checking it

```sh
glow-up status --cwd /path/to/project
```

For the refresh project this shows the latest attempt, the last full success,
its age in hours and each source's result. The session briefing names failed
sources and the next step. `status` warns once the digest is older than
`refresh.stale_after_hours`, which fits a daily schedule with two hours of
slack. For another schedule, set it to your interval plus some slack.
