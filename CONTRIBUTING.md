# Contributing

Thanks for helping improve Glow Up. Small pull requests and bug reports that
someone else can reproduce are the easiest to merge.

## Before you start

- **Bug:** search the existing issues, then include a small reproduction with
  made-up data.
- **Larger change:** open an issue or discussion first. Describe the problem
  and the result you want.
- **Docs fix or small fix:** go straight to a pull request.

Never include private context, tokens, transcripts, database files, backup
files or account configuration. Use fictional projects and temporary folders
in examples. Report security problems through [SECURITY.md](SECURITY.md).

## Development

Clone your fork and install [uv](https://docs.astral.sh/uv/getting-started/installation/).
The project uses Python 3.14 and the versions in `requirements.txt`.

```sh
./scripts/check
```

This installs into a temporary folder, runs the unit tests, checks that a
second install changes nothing and uninstalls. It leaves your own setup alone,
schedules no job and removes its files when it exits. The tests need no model account. They
must never make a paid call or read real user data.

To keep an installation around for inspection:

```sh
./install --home /absolute/path/to/test-home
/absolute/path/to/test-home/.local/share/agent-context/.venv/bin/python \
  -m unittest discover -s runtime -v
```

## Project layout

| Area | Responsibility |
| --- | --- |
| `runtime/agent_context.py` | Commands and hook entry points |
| `runtime/context_store.py` | Settings, project lookup and local memory |
| `runtime/team_runtime.py` | Adviser processes, waits and failure handling |
| `runtime/install_local.py` | Installation and configuration rollback |
| `runtime/uninstall_local.py` | `uninstall` |
| `runtime/operating_config.py` | `config show`, `set` and `reset` |
| `runtime/codex_trust.py` | Saved Codex trust for registered projects |
| `runtime/disclosure.py`, `runtime/tool_privacy.py` | Disclosure checks |
| `runtime/turn_handoff.py` | Hand-off of long Conductor turns |
| `runtime/migrate_local.py` | `migrate` |
| `runtime/refresh_context.py` | Optional source refresh and local cleanup |
| `runtime/templates/` | Installed instructions and skills |
| `runtime/test_*.py` | Unit and regression tests |
| `evals/` | The quality and carry-over tests, their made-up tasks and results |
| `docs/` | Reference pages |
| `CHANGELOG.md`, `scripts/release-notes` | Release notes |

## Changing a default

Adviser defaults live in `ADVISER_DEFAULTS` in `runtime/team_runtime.py`: the
model, its effort and the oldest client release that accepts it. Setting
defaults live in `runtime/context_store.py`. Tests fail until `README.md` and
`docs/settings.md` show the new values.

After you change an adviser default, check it with one small real call from an
isolated installation:

```sh
./install --home /absolute/path/to/test-home
/absolute/path/to/test-home/.local/bin/glow-up adviser test
```

## Releasing

1. Set `VERSION` in `runtime/agent_context.py`.
2. Add a `## <version> (<date>)` entry at the top of `CHANGELOG.md`. Keep each
   paragraph and list item on one line, because GitHub shows a release's line
   breaks as written. Tests check the version and the line format.
3. Merge, then tag that commit and push the tag, with the version in place of
   `X.Y.Z`:

```sh
git tag vX.Y.Z
git push origin vX.Y.Z
```

The release workflow publishes a GitHub release with that changelog entry as
its notes. It refuses a tag that does not match `VERSION`.

## What makes a change easy to review

- Reuse existing helpers and keep current callers and settings working.
- Keep installation repeatable, and test under an isolated home.
- Add a regression test for each behavior change, above all for project
  isolation, retention, process cleanup, failure handling and disclosure
  checks.
- Keep provider failures recoverable and advisers without tools.
- Keep instructions short and examples free of any real company.
- Write comments that say why. Delete a comment that repeats the code or
  describes old behavior, and prefer a name, a type or a test where one can
  carry the rule. This follows
  [pstack's comment review](https://github.com/cursor/plugins/blob/main/pstack/skills/no-comments/SKILL.md).
- In the pull request, describe the behavior you changed and how you checked
  it.

Run `./scripts/check` before you submit. CI repeats it on macOS and Linux.
Passing tests cannot prove a change works with every hosted model or client,
so say what you ran and what you left unverified.

## Measuring quality

`evals/quality.py` compares Claude Code sessions with and without Glow Up on
17 made-up tasks. [evals/README.md](evals/README.md) has the method, the
latest result and its limits.

```sh
python3 evals/quality.py selftest
python3 evals/quality.py run --max-total 3
```

`selftest` is free and runs with the unit tests. `run` starts 204 paid
sessions on your own Claude account, about $0.75 on `claude-haiku-5-5`, and
needs macOS. Run it after you change what a session loads: the instruction
templates, the hooks or context retrieval. Read every answer that did not
pass before you trust a count, then put the new result in `evals/README.md`.

`evals/carryover.py` tells one session a preference, a decision or a fact,
then checks that a fresh session follows it. Claude Code's own memory is one
of its baselines.

```sh
python3 evals/carryover.py selftest
python3 evals/carryover.py run --max-total 4
```

`run` starts 858 paid sessions, about $2.60 on `claude-haiku-5-5`. Run it after
you change what a session saves or how saved lines load.

`runtime/evaluate_context.py` is an older opt-in pilot. On six made-up
decision cases it compares the task alone, facts pasted by hand, facts loaded
by the runtime, and the runtime answer after advice. It uses fictional context
in a temporary store and reads only the adviser definitions from your
settings.

```sh
~/.local/share/agent-context/.venv/bin/python runtime/evaluate_context.py \
  --live --trials 2 --output .context/context-pilot.json
```

Two trials make up to 20 model calls and can cost money. Pick a new output
filename for each run, because an existing report is never overwritten.

Earlier pilots, each a dated record:

- [Supplied-context pilot](experiments/context-pilot.md)
- [First use and ten project tasks](experiments/first-use-and-project-tasks.md)
- [Plain and structured handoffs](experiments/handoff-pilot.md)

## License

By submitting a contribution, you agree that it is licensed under the
project's [MIT license](LICENSE). Follow the
[Code of Conduct](CODE_OF_CONDUCT.md).
