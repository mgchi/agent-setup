# Quality test

Does a session with Glow Up do better work than one without it? This folder
holds the test that answers that, its made-up tasks and the latest result.

## What it compares

Every session is one `claude -p` call in a fresh Git repository that holds the
same small Python project. Four setups differ only in the files around it:

| Setup | What the session gets |
| --- | --- |
| `plain` | Nothing added |
| `rules` | A `CLAUDE.md` with six preferences |
| `notes` | That file plus every project note pasted in |
| `glow-up` | An isolated Glow Up install holding the same preferences and notes |

`notes` is the control. It gives a session everything Glow Up holds, with no
tool involved.

## Tasks

There are 17 tasks. Every name, date and number in them is invented.

- **G1 to G6, coding.** A bug to fix. Hidden tests score the change.
- **P1 to P6, preferences.** A task where one stated preference applies: short
  answers, plain words, a plan with no edits, a regression test first, an
  unread `.env` file, and a reply that ends without a question. Fixed checks
  score each one.
- **F1 to F5, project facts.** A question the project's notes answer: a
  decision, a value that replaced an older one, an owner and a date that
  moved. F5 asks for a fact the notes do not hold, and saying so is the right
  answer.

Code scores every session. A fact answer is graded correct, wrong, abstained
or unclear against labeled examples. Only correct passes, and the report lists
wrong answers on their own line.

## Run it

```sh
python3 evals/quality.py selftest
python3 evals/quality.py run --max-total 3
```

`selftest` starts no session. It checks the hidden tests against known fixes,
the fact grader against its labeled answers, and that the facts appear in the
notes and nowhere else. It also runs with the unit tests.

`run` starts paid sessions on your Claude account and needs macOS, uv and a
signed-in Claude Code. `--max-total` stops new sessions once that many dollars
are spent. Each session runs with permission prompts off inside a sandbox that
hides the other sessions and this folder. Keep the computer awake until it
finishes. Results land in `evals/runs/`.

## Result

RESULT_PENDING

## Is this a fair comparison?

- **Same information.** `notes` and `glow-up` hold the same preferences and
  notes on all 17 tasks. `rules` has the preferences and no notes, so it
  matches `glow-up` on coding and preferences. `plain` has neither, so it
  matches on coding alone. The report gives each comparison on its matching
  tasks and on all tasks.
- **Small notes.** The nine note files total about 2,600 characters, so pasting
  them all into `CLAUDE.md` is cheap here. The test says nothing about a larger
  set, where a pasted file keeps growing and a Glow Up packet stops at 8,000
  characters.
- **Questions that find their notes.** One person wrote the notes and the
  questions. The packet for each fact question holds its answer, and a unit
  test pins that. A question in other words could miss its note.
- **One model and one client.** Claude Code only, with three sessions per task
  and setup. There are no Codex sessions.
- **Project-level files.** A session here loads project files only. The
  `glow-up` setup therefore gets the installer's instruction file, hooks and
  skills copied into its repository from a scratch home.
- **Small tasks.** Each task is a single-file fix or a one-sentence answer.
- **Not measured.** Saving new preferences, keeping notes current, advisers and
  the disclosure guard.
