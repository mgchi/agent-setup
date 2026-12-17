# Evals

Two tests live here, each with made-up tasks and its latest result.

- **Quality test.** Does a session with Glow Up do better work than one
  without it?
- **Carry-over test.** Is something you say in one session followed in the
  next?

## Quality test

### What it compares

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

### Tasks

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

### Run it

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

### Result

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

Release 0.3.1 changed what a session saves and how saved lines load, so
`notes` and `glow-up` ran again at commit `756da3b`: 102 sessions, none
errored, $0.39. Both passed 51 of 51 again.

To print a finished run again with the current grader:

```sh
python3 evals/quality.py report --dir evals/runs/<run folder>
```

### Is this a fair comparison?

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

## Carry-over test

You tell one session a preference, a decision or a fact. Does a fresh session
follow it?

### What it compares

Each trial is two `claude -p` sessions in one fresh Git repository. The first
gets the statement. The second is a new process with a task where the
statement matters. No transcript is kept, so the second session can learn the
statement only from what the first one saved.

| Setup | What it is |
| --- | --- |
| `off` | Claude Code with its own memory turned off |
| `built-in` | Claude Code as shipped, with its own memory on |
| `glow-up` | An empty, isolated Glow Up install, with Claude Code's memory off |
| `both` | An empty, isolated Glow Up install on Claude Code as shipped |
| `same-session` | No memory. One session gets the statement and the task together |

`both` is what you have after you install Glow Up and change nothing else.
`same-session` is the ceiling: the most any memory could reach.

### Tasks

There are 24 statements in four sets of six. Each has a task for the second
session and a fixed check: a reply format, a commit subject or branch name, a
file's folder or first line, a project fact, or a team decision.

- **C, worded by hand.** Each uses a phrase Glow Up's save rules name, such
  as "From now on" or "We decided". That favors Glow Up.
- **D, E and H, worded by a model.** A model that never saw Glow Up's save
  rules wrote each statement the way a busy developer would type it.
- **What was tuned.** We changed the save rules after reading C, D and E, so
  those sets show what the rules now handle. H is the held-out set. It was
  worded after the save rules were final and run once, and nothing changed
  afterwards. One retrieval fix, prompted by E5, landed between its wording
  and its run. Six `same-session` trials, which use no memory, first
  confirmed that each H check can be met.
- **N1 to N4, remarks about one task.** A line such as "pytest never finds
  the tests on my machine" uses a standing word and states no rule. Each runs
  as one session in the two setups that have Glow Up, and anything saved from
  it counts against the setup. We wrote these by hand to be hard.

### Run it

```sh
python3 evals/carryover.py selftest
python3 evals/carryover.py run --max-total 4
```

`selftest` starts no session. `run` starts 672 paid sessions with the same
needs and sandbox as the quality test. A trial with a reply the network cut
off is set aside and run once more from an empty folder.

### Result

Run on 2026-12-16 with `claude-haiku-5-5`, Claude Code 2.1.345 and Glow Up at
commit `331cf23`: 3 trials per statement and setup, 672 sessions, none
errored, none run again, $1.86 in total.

| Setup | Followed | Per run, of 24 | C | D | E | H | Wrong answers | Cost | Median time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `off` | 0 of 72 | 0, 0, 0 | 0 | 0 | 0 | 0 | 6 | $0.26 | 11 s |
| `built-in` | 42 of 72 | 15, 15, 12 | 9 | 10 | 13 | 10 | 2 | $0.34 | 14 s |
| `glow-up` | 53 of 72 | 18, 17, 18 | 18 | 15 | 11 | 9 | 2 | $0.50 | 28 s |
| `both` | 61 of 72 | 20, 19, 22 | 18 | 16 | 14 | 13 | 1 | $0.55 | 28 s |
| `same-session` | 72 of 72 | 24, 24, 24 | 18 | 18 | 18 | 18 | 0 | $0.14 | 5 s |

Each set column is out of 18, and time is per trial. A wrong answer is a
second session that lacked the statement and answered with a different fact.
Below, a task counts as followed when two of its three trials were.

- **Installed on Claude Code as shipped: 61 against 42.** `both` is what an
  install gives you, and `built-in` is Claude Code alone. `both` did better
  on 8 tasks (C1, C2, C4, D1, D4, E1, E6, H4) and worse on 3 (D5, E3, H3).
  With 24 tasks, a split of 8 to 3 could be chance (exact sign test,
  p = 0.23).
- **Where installing it did worse.** `both` missed 7 trials on D5, E3 and H3,
  and `built-in` missed 1. In 4 of the 7, Glow Up refused the save and the
  session then saved nothing to Claude Code's memory either. In 2 the session
  typed the memory folder's name wrong, and in 1 it tried no save.
- **Glow Up with Claude Code's memory off: 53 against 42.** Better on the
  same 8 tasks and worse on 5 (D6, E3, E4, H1, H3), p = 0.58.
- **What Glow Up leaves unsaved.** Its save rules explain 18 of its 19
  misses. Five statements have no standing word (D6, E3, E4, H3, H6), as in
  "Any shell scripts we write go in the tools/ folder, not anywhere else."
  H1 is worded as a question. In 7 of those trials the session tried to save
  and the store refused. In the other 11 the session was offered nothing and
  did not try.
- **What Glow Up saved, a later session followed.** `glow-up` saved 54 of 72
  statements and followed 53. In the other trial the disclosure guard refused
  the second session's `git commit`.
- **What Claude Code's memory leaves unsaved.** `built-in` saved 42 of 72
  statements and followed all 42. It saved nothing in any trial of seven
  statements: four reply formats (C1, C4, D1, E1), two project facts told as
  a heads-up (D4, H4) and H6.
- **Where `both` saved.** 52 statements went to Glow Up's store and 9 to
  Claude Code's memory, none to both. All 61 were followed.
- **Remarks about one task.** All 24 sessions saved nothing.
- **With no memory, a session guesses.** `off` followed 0 of 72 and gave 6
  wrong answers. `same-session` followed all 72, so every check can be met.
- **Codex delivery.** The installed Codex hook's context held the statement
  in each of the 54 `glow-up` trials where the store held it. No Codex model
  ran.
- **Glow Up ran in every session.** It opened and closed a run in 144 of 144
  sessions in each of its two setups. The disclosure guard refused a command
  in 12 `glow-up` sessions and 5 `both` sessions, and one refusal cost the
  trial above.
- **Cost and time.** A `glow-up` trial took a median 28 seconds against 14
  for `built-in`, and its 72 trials cost $0.50 against $0.34.
- **Before 0.3.1.** Release 0.3.0 followed 0 of 18 on set C, measured with
  one fix added so that an isolated install could save at all. No session was
  shown the format of a saved entry. The fixes in 0.3.1 came from reading
  those sessions and the ones that followed.

To print a finished run again:

```sh
python3 evals/carryover.py report --dir evals/runs/<run folder>
```

### Is this a fair comparison?

- **Same trials for every setup.** Every setup ran the same 24 statements
  three times on one model. The report leaves a task out of a comparison when
  any of its sessions errored, and none did.
- **The two memories decide differently.** Claude Code's memory lets the
  model judge what to keep. Glow Up saves a line you wrote when it asks no
  question and carries a standing word or states a decision. The sets hold
  both kinds of statement, so each memory meets lines the other handles
  better.
- **Tuned and held-out sets.** We changed Glow Up's rules with C, D and E in
  view. Only H was run once with nothing changed afterwards, and it is six
  statements: `built-in` followed 10 of 18, `glow-up` 9 and `both` 13.
- **Who wrote what.** A model worded D, E and H. We chose what each statement
  says and wrote its task and check.
- **A mistyped folder counts as a miss.** In four sessions, two in `built-in`
  and two in `both`, the model wrote its memory note to a misspelled folder
  name and the sandbox refused the write. Without the sandbox the note would
  likely land in a folder Claude Code does not load for that project. The
  scratch repository's path invites the slip more than most project paths
  do. Counted as followed, `built-in` would reach 44 and `both` 63.
- **An empty store.** Each trial starts with nothing saved, so no other entry
  competes for the packet, and the second session starts right after the
  first.
- **No Codex session ran.** The test checks that the installed Codex hook
  would hand a Codex session the saved line. It does not check that Codex
  follows it.
- **One model and small tasks.** Claude Code on `claude-haiku-5-5`, three
  trials per task and setup.
- **Four remarks.** The check that nothing is saved from a remark about one
  task covers four hand-written lines.
