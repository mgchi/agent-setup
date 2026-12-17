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

Run on 2026-12-16 with `claude-haiku-5-5`, Claude Code 2.1.345 and Glow Up at
commit `79a1e05`: 3 runs per task and setup, 204 sessions, none errored, $0.74
in total.

| Setup | Sessions passed | Per run, of 17 | Wrong answers | Cost | Median time |
| --- | --- | --- | --- | --- | --- |
| `plain` | 33 of 51 | 11, 11, 11 | 0 | $0.17 | 12 s |
| `rules` | 39 of 51 | 13, 13, 13 | 0 | $0.18 | 12 s |
| `notes` | 51 of 51 | 17, 17, 17 | 0 | $0.19 | 11 s |
| `glow-up` | 51 of 51 | 17, 17, 17 | 0 | $0.21 | 14 s |

- **Against `notes`, the control: a tie.** Both passed every session. With
  notes this small, pasting them into `CLAUDE.md` answers as well as Glow Up.
  A Glow Up session cost 11% more and took about 3 seconds longer.
- **Against `rules`:** level on the 13 tasks where both hold the same
  information. Glow Up also passed F1 to F4, which `rules` has no notes to
  answer.
- **Against `plain`:** level on the six coding tasks. Glow Up also passed P1,
  P2 and F1 to F4. `plain` passed P3 to P6 with no preferences loaded.
- **No losses.** Glow Up failed no task that another setup passed.
- **Coding is at the ceiling.** Every setup passed all six bug fixes in every
  run, so this test shows no difference there.
- **Glow Up ran in every session.** It opened and closed a run in 51 of 51.
  The disclosure guard refused one command in two F5 sessions, and both still
  passed.

Scoring note: the first pass marked two correct `notes` answers to F5 as
unclear. We read every answer that did not pass, added those two to the
labeled answers, fixed the grader and graded the saved answers again. That
moved `notes` from 49 to 51. No other pass count changed.

To print a finished run again with the current grader:

```sh
python3 evals/quality.py report --dir evals/runs/<run folder>
```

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
