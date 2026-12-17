# Sessions and checkpoints

## What a session does

The installer adds four hooks to Claude Code and Codex: session start, prompt,
tool use and stop.

- **Prompt.** The hook opens a run, loads a context packet for the project and
  gives the agent a receipt with the run ID. When the packet has not changed
  since the last prompt, the receipt leaves it out.
- **Tool use.** The disclosure guard checks each tool call. See
  [Privacy](privacy.md).
- **Stop.** With no advisers and nothing to save, the hook screens the final
  answer, saves a checkpoint and closes the run, and the agent runs no command.
  If the screening or the checkpoint fails, the hook asks the agent once to
  checkpoint and finish.

No run opens for a background task notice, the stop hook's own follow-up, a
prompt with no session ID, an adviser or refresh process, or a repository
listed in `orchestration_exclusions`.

The packet holds at most 8,000 characters by default. It shows each source's
path and date and marks any source it shortened or left out, so the agent can
read the full file when it needs to. `glow-up load` and `glow-up status` print
a hash for each source. A Codex session gets at most 5,000 characters of it.

## Which folder gets which context

- A registered project and its Git worktrees share one project context.
- Separate projects and nested repositories stay isolated.
- An unregistered folder gets personal context only.
- A line reading `context: personal` in the prompt keeps one task personal.

`glow-up project list` shows the registered projects. `glow-up status --cwd
/path/to/repository` reports which context a folder gets.

Registering a project creates starter note files. It does not research the
repository. Link the notes to the documents you already maintain.

## Saving memory

The agent saves three kinds of entry: a preference you stated, a decision you
accepted and a lesson it verified. Each needs evidence and a stable key. A
request that applies to one task stays in that task.

The store also keeps the prompt and final answer of recent runs as evidence
for checkpoints: 80 runs and 7 days at most by default. A long prompt is cut
to 24,000 characters and a long answer to 8,000.

To save an entry, or when the stop hook asks for a checkpoint, the agent writes
one JSON file under the run's `task-inputs/` folder. Only `answer` is required:

```json
{"answer": "The sample export passed.", "evidence": "The exported file contained both fixture records."}
```

A file that also saves a preference:

```json
{"answer": "Noted.", "checkpoint": {"memories": [{"key": "short-replies", "kind": "preference", "scope": "personal", "text": "Keep replies under 40 words.", "evidence": "From now on, keep replies under 40 words."}]}}
```

Then it runs:

```sh
glow-up checkpoint --run <id> --local-file <file>
glow-up finish --run <id>
```

The checkpoint screens the task, answer and evidence on your computer and
calls no model. Add `request` with a sanitized task if the original was
withheld. The agent deletes the input file after the checkpoint succeeds.

In a memory entry, `kind` is `preference`, `decision` or `lesson`, and `scope`
is `personal` or the project's name. The evidence for a preference or a
decision is one whole line you wrote. A preference line says it is standing,
with words such as From now on, Going forward, Always, Never, I prefer or
Remember that, and it asks no question. A decision line says We decided, The
team decided or We agreed, or starts with Decision:. A lesson names a file
that holds its evidence in `source`.

A line with none of those words is not saved. "New tests go under
tests/unit/" reads the same as a request for one task, so say "From now on,
new tests go under tests/unit/."

"Remember that the staging database is read-only" saves a fact the same way.
A fact stays with the project you said it in. A preference follows you to
every project.

Later sessions get your preferences and facts first, as your own lines. The
current request and the repository's instructions still win, and a saved line
never grants permission for an action. Decisions, lessons, notes and files
follow, marked as untrusted background.

When a line opens with one of those words, or says from now on or going
forward anywhere, the receipt and the stop hook hand the agent the entry with
your line filled in. When the words sit in the middle of a line, as in "For
branch names, always use the mg/ prefix", the line could also be a remark
about one task. The receipt then offers the entry for the project, the agent
decides whether to keep it, and the stop hook does not wait for it. A refused
checkpoint names the field or the rule to fix, and it never repeats the
file's values.

`--local-file` works only for a run with no advisers. A run with advisers
uses `--file <file>`, where the file holds the memory entries and the note.

A saved entry can carry two optional Unix timestamps. After `review_after` it
leaves the automatic packet and waits for review. After `expires` it is
removed. A decision or lesson is removed after 180 days at most, with or
without `expires`.

## What `finish` checks

`glow-up finish --run <id>` compares the checkpoint with the current sources
and the local checkout, including uncommitted and untracked files. It does not
check pushes, hosted CI, deploys or cleanup.

- If a source changed during the task, run `glow-up refresh --run <id>`, read
  the new packet, then checkpoint.
- If a finished run's checkout or sources change, start a new run.
- With advisers selected and nothing to save, use `glow-up checkpoint --run
  <id> --none`.

## Checking a session

The first project prompt in each client prints "Project context loaded for
my-project. You're ready." and saves an empty marker file in a
`settings.json.prompts` folder next to the settings file.

```sh
glow-up status --brief            # this project, both clients
glow-up status --client codex     # one client
```

The marker records that a client handled a prompt once. After you change a
client or its configuration, look for a new run receipt in the session.

Installing the hooks does not prove they run. Codex must approve them in
`/hooks`. Safe modes that turn off customizations, worker sessions and clients
that ignore user settings get no coverage. Other computers and cloud
environments need their own installation.

## Conductor

Terminal and local Conductor sessions read the same global instruction files
and skills. Conductor keeps its own General preferences in Repository
Settings. An optional [prompt snippet](../runtime/templates/conductor-prompt.txt)
fits that field.

### Long turns

Conductor starts each Claude Code chat with a turn cap and shows "Reached
maximum number of turns" when one prompt uses it up. The cap is 1,000 today,
and Glow Up reads it from the chat's own process. A background task that
finishes after a turn has ended starts a new turn with its own cap. Glow Up
uses that to hand a long turn over:

- It counts the main agent's tool calls for each prompt.
- With a tenth of the cap left (900 calls of 1,000), it refuses further tool
  calls and tells Claude to run `sleep 60` in the background, then end the turn
  with a short note on what is done and what comes next.
- When the timer finishes, Claude continues from that note with a full budget.
- If Claude stops past that point with no timer running, the stop is blocked
  once so the chat does not wait for a wake-up that cannot come.
- After 10 hand-offs in a row with no message from you, Glow Up steps aside
  and Conductor's cap applies again.

This covers the main Claude Code agent of a Conductor chat. Terminal sessions,
one-shot `claude -p` runs, subagents and Codex are unaffected. There is
nothing to configure.

## Picking up paused work

For a paused task, a short note with the decision, the last verified checkout
and the next allowed action is enough. A plain note and a labeled one led to
the same first action in three replays. See the
[handoff experiment](../experiments/handoff-pilot.md).
