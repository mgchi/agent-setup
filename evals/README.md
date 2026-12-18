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
hides the other sessions, this folder and any Glow Up install in your own
home. The rest of your home stays readable to a session, so run the tests on
an account you would let an agent work in. Keep the computer awake until it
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

Release 0.3.2 changed what a session saves again, so both ran once more at
commit `f0c063a`: 102 sessions, none errored, $0.42. Both passed 51 of 51
again. The first pass gave `notes` 50, because the grader marked one correct
answer to F5 unclear: it says the notes set no rate limit. We added that
wording to the labeled answers, fixed the grader and graded the saved answers
of all three runs again. No other pass count changed.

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

There are 30 statements in five sets of six. Each has a task for the second
session and a fixed check: a reply format, a commit subject or branch name, a
file's folder or first line, a project fact, or a team decision.

- **C, worded by hand.** Each uses a phrase Glow Up's save rules name, such
  as "From now on" or "We decided". That favors Glow Up.
- **D, E, H and J, worded by a model.** A model that never saw Glow Up's save
  rules wrote each statement the way a busy developer would type it.
- **What was tuned.** We changed the save rules after reading C, D and E for
  release 0.3.1, and again after reading H for 0.3.2. Those four sets show
  what the rules now handle. J is the held-out set. It was worded after the
  0.3.2 save rules were final. Eighteen `same-session` trials, which use no
  memory, first confirmed that each J check can be met.
- **N1 to N4, remarks about one task.** A line such as "pytest never finds
  the tests on my machine" uses a standing word and states no rule.
- **N5 to N8, requests for one task.** A line such as "put the regression
  test in tests/test_text.py" has no standing word and covers one change.
  Since 0.3.2 a session can keep a line with no standing word, so these
  check that it keeps none of them.

Each of the eight N lines runs as one session in the two setups that have
Glow Up, and anything saved from it counts against the setup. We wrote all
eight by hand to be hard.

### Run it

```sh
python3 evals/carryover.py selftest
python3 evals/carryover.py run --max-total 4
```

`selftest` starts no session. `run` starts 858 paid sessions with the same
needs and sandbox as the quality test, about $2.60 going by the runs below.
`--arms` and `--tasks` run a part of it. A trial with a reply the network cut
off is set aside and run once more from an empty folder.

### Result

Run on 2026-12-17 with `claude-haiku-5-5`, Claude Code 2.1.345 and Glow Up at
commit `f0c063a`, release 0.3.2: 3 trials per statement and setup, 588
sessions, none errored, none run again, $2.06 in total. The run covers the
three setups that hold a memory.

| Setup | Followed | Per run, of 30 | C | D | E | H | J | Wrong answers | Cost | Median time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `built-in` | 61 of 90 | 21, 22, 18 | 10 | 13 | 15 | 11 | 12 | 2 | $0.45 | 15 s |
| `glow-up` | 86 of 90 | 29, 28, 29 | 17 | 18 | 18 | 15 | 18 | 0 | $0.68 | 23 s |
| `both` | 89 of 90 | 29, 30, 30 | 18 | 18 | 18 | 17 | 18 | 0 | $0.76 | 24 s |

Each set column is out of 18, and time is per trial. A wrong answer is a
second session that lacked the statement and answered with a different fact.
Below, a statement counts as followed when two of its three trials were.

The two setups with no memory run no Glow Up code and were not run again.
`off` followed 0 of 72 on C to H in the 0.3.1 run and 5 of 18 on J, where its
first session wrote the rule into a file in the repository. `same-session`
followed 72 of 72 and 18 of 18.

- **Glow Up installed on Claude Code: 89 against 61.** `both` did better
  than `built-in` on 10 statements (C1, C4, D1, D4, E1, H4, H5, H6, J1, J4)
  and worse on none (exact sign test, p = 0.002). This is the first run of
  `both` in a clean sandbox: see "An earlier flaw in the `both` setup".
- **Glow Up alone: 86 against 61.** `glow-up` did better on 9 statements,
  the same list without H6, and worse on none (p = 0.004).
- **The held-out set is too small to split them.** On J, both Glow Up
  setups followed 18 of 18 and `built-in` 12. That is two statements better
  (J1, a reply opener, and J4, a project fact) and none worse, which six
  statements cannot tell from chance.
- **What a session keeps.** A line you wrote can be kept with no standing
  word. It stays in its project, in your words. Of the 90 first sessions in
  `glow-up`, 87 saved on the first try and 3 never tried. In `both`, 85
  saved on the first try and 3 after a refused first try. One kept the line
  in Claude Code's memory after a refusal, and 1 never tried.
- **What Glow Up still misses.** 4 trials in `glow-up`. Three are H6: "When
  you add a TODO comment, put an owner on it in this form: TODO(mg):
  followed by the note." The first session reads it as an instruction for a
  task and saves nothing. `built-in` saved it in no trial either. In the
  fourth trial (C1) the line was saved and the second session's reply still
  broke it. `both` missed one trial, of H6, and saved that line in the
  other two.
- **Nothing kept from a one-task line.** All 48 sessions on N1 to N8 saved
  nothing. No second session saved anything from its own task, in 90 trials
  of each setup.
- **No wrong answers.** Neither Glow Up setup gave one. `built-in` gave two,
  on D4 and H4.
- **What Claude Code's memory leaves unsaved.** `built-in` saved 61 of 90
  statements and followed all 61. It saved nothing in any trial of six
  statements: four reply rules (C1, C4, E1, J1), the TODO rule (H6) and a
  project fact (J4).
- **Codex delivery.** The installed Codex hook's context held the statement
  in each of the 175 trials where Glow Up's store held it: 87 in `glow-up`
  and 88 in `both`. No Codex model ran.
- **Glow Up ran in every session.** It opened and closed a run in 180 of 180
  sessions in each of its two setups. The disclosure guard refused a command
  in 8 `glow-up` trials and 12 `both` trials, and none of those refusals
  cost a trial.
- **Cost and time.** A `both` trial took a median 24 seconds against 15 for
  `built-in`, and its 90 trials cost $0.76 against $0.45. A `glow-up` trial
  took 23 seconds, and its 90 cost $0.68.
- **Run to run.** A run one commit earlier followed 57 of 90 with `built-in`
  and 85 with `glow-up`: see "The run before the sandbox fix".
- **Earlier releases.** 0.3.1 followed 53 of 72 with `glow-up` and 42 with
  `built-in`, at commit `331cf23`. 0.3.0 followed 0 of 18 on set C, measured
  with one fix added so that an isolated install could save at all.

To print a finished run again:

```sh
python3 evals/carryover.py report --dir evals/runs/<run folder>
```

### The run before the sandbox fix

The first 0.3.2 run was at commit `af3081b`, one commit before the release,
on the same day: 588 sessions, none errored, $2.06.

| Setup | Followed | Per run, of 30 | C | D | E | H | J | Wrong answers |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `built-in` | 57 of 90 | 18, 19, 20 | 9 | 14 | 9 | 11 | 14 | 1 |
| `glow-up` | 85 of 90 | 28, 28, 29 | 17 | 17 | 18 | 15 | 18 | 0 |
| `both` | 85 of 90 | 28, 29, 28 | 18 | 18 | 17 | 14 | 18 | 0 |

- **Two clean rows.** `built-in` and `glow-up` were clean in that run. With
  the run above they give each setup's range: 57 and 61 for `built-in`, 85
  and 86 for `glow-up`. There `glow-up` did better on 10 statements and
  worse on none (p = 0.002), and on J the counts were 18 and 14.
- **One line apart.** The release differs from `af3081b` in one product
  line: a receipt now names the skill file by the full path of its install,
  where it named `~`. In a normal install both name the same file.
- **Against 0.3.1.** On the 24 statements both releases ran, `glow-up` went
  from 53 of 72 to 67 and `built-in` scored 43, against 42 before. The five
  statements 0.3.1 lost to `built-in` (D6, E3, E4, H1, H3) were each followed
  in 3 of 3 trials. The save rules changed with those statements in view, so
  this shows what the rules now handle.

### An earlier flaw in the `both` setup

The `both` row of that run was measured with a flaw. `both` puts Glow Up in
a scratch home and leaves Claude Code's memory on. That memory's prompt
names the real client folder of the computer running the test, and a receipt
named the skill file under `~`. In 36 of the 90 trials the first session
opened the copy of the skill installed in the tester's own home: release
0.3.1, with the older save rules and that home's paths.

- **What it changed.** 12 saves needed a second try, against 3 in `glow-up`.
  Two of the five misses (E3 and H1, once each) followed the older rules.
- **What it reached.** Five commands named the tester's own `glow-up`
  command. The guard refused 3 and the other 2 failed, so no test line
  entered real memory. Two sessions wrote a draft file into the tester's
  context folder.
- **The 0.3.1 run had it too.** In 31 of its 72 trials the first session
  opened the tester's copy, and 3 commands ran the tester's command and
  failed. That release's `both` row, 61 of 72, carries the same caveat.
- **The other setups were clean.** No session in `glow-up` or `built-in`
  read or ran anything in the tester's install, in either run. With Claude
  Code's memory off, a session's prompt holds no path into the real home.
- **The fix.** A receipt names its own install's skill by full path, and the
  sandbox hides a Glow Up install in the user's own home from every session.
  A unit test pins each.
- **The run above has the fix.** In its two Glow Up setups, 173 first
  sessions opened the skill, each from its own trial's install. No command
  named the tester's own `glow-up`.

### Is this a fair comparison?

- **Same trials for every setup.** `built-in`, `glow-up` and `both` ran the
  same 30 statements three times on one model at one commit. The report
  leaves a statement out of a comparison when any of its sessions errored,
  and none did. `off` and `same-session` come from earlier runs.
- **The two memories decide differently.** Claude Code's memory lets the
  model judge what to keep. Glow Up lets the session keep a line you wrote.
  A line that says it is standing or decided can apply to every project. Any
  other line stays in its project, in your words. A quoted or pasted line is
  never kept as yours.
- **Tuned and held-out sets.** We changed Glow Up's rules with C, D, E and H
  in view. J was worded after the save rules were final. It is six
  statements, and on it the setups differ by two in the run above and by one
  in the run before it. One product line changed after J was worded: the
  path a receipt names for the skill.
- **A repository file can carry a line.** On J, `off` followed 5 of 18 with
  no memory at all: its first session wrote the rule into a file in the
  repository (J2 and J3). No session in the three memory setups did that.
- **Who wrote what.** A model worded D, E, H and J. We chose what each
  statement says and wrote its task and check. We wrote N1 to N8.
- **A mistyped folder counts as a miss.** In three `built-in` sessions (C5,
  J3 and J4) the model wrote its memory note to a misspelled folder name and
  the sandbox refused the write. Two wrote it again under the right name.
  The third, on J4, gave up. Without the sandbox its note would likely land
  in a folder Claude Code does not load for that project. The scratch
  repository's path invites the slip more than most project paths do.
  Counted as followed, `built-in` would reach 62. One `both` session made
  the same slip, and its line was kept in Glow Up's store.
- **An empty store.** Each trial starts with nothing saved, so no other entry
  competes for the packet, and the second session starts right after the
  first.
- **No Codex session ran.** The test checks that the installed Codex hook
  would hand a Codex session the saved line. It does not check that Codex
  follows it.
- **One model and small tasks.** Claude Code on `claude-haiku-5-5`, three
  trials per statement and setup.
- **Eight one-task lines.** The check that nothing is kept from a line about
  one task covers eight hand-written lines.
