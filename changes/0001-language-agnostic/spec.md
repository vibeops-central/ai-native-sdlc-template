# Spec: 0001-language-agnostic

Status: approved
Risk: higher
<!-- Approved by Natu (@nlauchande) on 2026-12-13, on a call. Claude set this line on his
     instruction. The acceptance lock is off, so there is no acceptance.lock to write. -->
<!-- draft -> approved (a human sets this here AND in intent.md; if sdlc.toml turns the lock on, they also run `python scripts/gate.py lock 0001-language-agnostic`) -> done -->
<!-- Risk: higher, because this change edits the gate tooling, CI and the agent's rules. -->

## Behaviour

### 1. The language setting
1. `sdlc.toml` gets a `language` key. Supported values: `python` and `typescript`. The
   value is compared without regard to case and surrounding spaces (`TypeScript` works).
2. No `language` key means `python`. The template ships with `language = "python"` written
   out, with a comment listing the supported values.
3. `python scripts/gate.py language` prints the language in lower case (`python` or
   `typescript`) and exits 0. CI uses it to decide what to install.
4. An unsupported value (for example `rust`, or a number) makes `check`, `test`, `pr-check`
   and `language` exit non-zero with:
   `sdlc.toml: language 'rust' is not supported. Supported: python, typescript.`
   The gate never falls back to Python.
5. A `sdlc.toml` that exists but can't be parsed makes those commands fail too, with
   `sdlc.toml can't be read, so the language is unknown.` The `Mode:` line is still
   printed first, so today's "bad settings file means lock off" output is unchanged.

### 2. Which files are acceptance tests
| Language | Test files in `tests/acceptance/<change>/` |
|---|---|
| python | `test_*.py`, `*_test.py` |
| typescript | `*.test.ts`, `*.spec.ts` (also `.tsx`, `.mts`, `.cts`, `.js`, `.jsx`, `.mjs`, `.cjs`) |

Other files in the folder (helpers, fixtures) are allowed and are hashed by the lock as today.

`gate.py check` fails if an approved change's acceptance folder holds test files of another
supported language: `0003-x: tests/acceptance/0003-x/test_a.py is a python test, but this
repo's language is typescript.`

### 3. `gate.py test`: run the tests, then prove they ran
As today, only approved (or done) changes with acceptance tests are run, and drafts are not.

- **python:** `python -m pytest -q -o junit_family=xunit1 --junitxml=<temp file> <folders>`
- **typescript:** `npx --no-install vitest run --reporter=json --outputFile=<temp file> --dir=tests/acceptance <folders>`
  (Vitest is the only TypeScript runner in this change. `--no-install` means the gate never
  downloads anything; the project installs its own dependencies first, with `npm ci`.
  `--dir=tests/acceptance` keeps Vitest inside the acceptance folders: it treats folder
  arguments only as substring filters, so without it the example's copy under `docs/` ran too.)

The exit code is not enough, because a config file outside the acceptance folder can stop
tests from running without touching them (a Vitest `exclude`, `passWithNoTests`,
`testNamePattern`, a root `conftest.py` that deselects or skips, `addopts = -k ...`). So
after the runner exits, the gate reads the report it asked for and fails unless, for every
approved change:

1. Every test file in the folder (section 2) appears in the report with at least one test.
2. Every test in those files passed. Skipped, todo, pending and xfail count as not passed.
3. For Python, every `test_*` function (and `Test*` class method) in each file, found by
   reading the file with Python's `ast`, appears in the report. This catches deselection,
   which leaves no trace in a report. Parametrised runs (`test_x[a]`) count as `test_x`.

Failures name the change, the file and the test, for example:
`0003-x: tests/acceptance/0003-x/greet.test.ts did not run. Check the test-runner config.`

If the runner can't be started, or writes no report, the gate fails with what to do. For
TypeScript: `Could not run Vitest. Install the project's dependencies first (npm ci).`

### 4. Config changes are visible in review
The run check in section 3 catches tests that stop running. As a second layer, `gate.py
pr-check` warns (in both lock modes) when a PR changes a test-runner config file:

- python: `conftest.py` anywhere outside `tests/acceptance/`, `pytest.ini`, `pyproject.toml`,
  `setup.cfg`, `tox.ini`
- typescript: `vitest.config.*`, `vite.config.*`, `vitest.workspace.*`, `package.json`

`this PR changes test-runner config (vitest.config.ts). Reviewer: check it does not stop
acceptance tests from running.` REVIEW.md gets the same line in its "Check" list.

### 5. The lock, the edit log, the hook and pr-check
They already work by path, not file type, and that stays as it is. This change adds tests
proving that a TypeScript test in an approved change is treated exactly like a Python one:
logged by the hook (lock off), blocked by the hook (lock on), caught by the lock hash, and
flagged by `pr-check`.

### 6. CI
`.github/workflows/sdlc-gates.yml` gets a step that runs `python scripts/gate.py language`
and saves the result. Only when it is `typescript`, CI sets up Node (`actions/setup-node`,
Node 22) and runs `npm ci` before the gates. Python setup and the existing steps stay as
they are, because the gate and its own tests are Python in every repo.

### 7. The TypeScript example
`docs/examples/greet-ts/` mirrors `docs/examples/greet/`: the same `0001-greet` intent,
spec and plan (written for `src/greet.ts`), `tests/acceptance/0001-greet/greet.test.ts`
with the same four behaviours, a `package.json` with Vitest and TypeScript as dev
dependencies and a `test` script, and an `sdlc.toml` with `language = "typescript"`. The
example's change stays `draft`, as the Python one does. It is checked once by hand before
merge (Decision 3), not in the template's CI.

### 8. Docs
- `docs/sdlc.md` gets a "Languages" section: the supported languages, how to set one,
  a TypeScript version of "Try it" (`cp -r docs/examples/greet-ts/. .`, `npm ci`), and
  "Add a language": one change per language, adding its runner, its test-file patterns,
  its config files and an example.
- `AGENTS.md` says the language is set in `sdlc.toml` and that `gate.py test` runs the
  acceptance tests in that language.
- `changes/0000-repo-init/plan.md` gets one step: set `language` in `sdlc.toml`.

### 9. Python stays as it is
With `python` (or no key), every existing test in `tests/sdlc/` passes with no change to its
assertions. The only differences a Python repo sees are the stricter "did it run" check in
section 3 and the config warning in section 4, so both languages behave the same
(Decision 1).

## Edge cases
- **No approved changes:** `gate.py test` prints `No approved changes with acceptance tests
  yet.` and exits 0, as today, in both languages. Node is not needed for that.
- **Vitest reports absolute paths, pytest relative ones.** The gate compares resolved paths.
- **A test file with no tests in it** (for example an empty `.test.ts`): fails rule 3.1.
- **Helper files** in an acceptance folder that aren't test files are not required to run.
- **Dynamic Python tests** the `ast` reading can't see are fine: the rule only checks that
  what it can see ran.
- **A conftest that turns failures into passes** is not caught by the run check. Section 4's
  warning and the reviewer are the defence there. The gate is a guardrail, not a sandbox.
- **Mixed-language repos** are out of scope: one language per repo.

## Acceptance tests
Each one maps to a test in `tests/acceptance/0001-language-agnostic/`. They are Python and
use a throwaway copy of the repo, like `tests/sdlc/`. TypeScript runs use a stand-in `npx`
on `PATH` that writes a Vitest-shaped report, so the tests don't need Node or the network.

| # | Given / when / then | Test |
|---|---|---|
| 1 | No `language` key: `gate.py language` prints `python`, and an approved Python change's tests run and pass | `test_default_language_is_python` |
| 2 | `language = "TypeScript"`: `gate.py language` prints `typescript` | `test_language_ignores_case` |
| 3 | `language = "rust"`: `check`, `test`, `pr-check` and `language` fail and name the supported languages | `test_unsupported_language_fails` |
| 4 | `sdlc.toml` can't be parsed: `check` fails, and still prints the `Mode:` line | `test_unreadable_settings_fail` |
| 5 | TypeScript repo: `gate.py test` calls `npx --no-install vitest run` with the JSON reporter and the approved folder, not the draft one | `test_typescript_runs_vitest_on_approved_only` |
| 6 | TypeScript, every test passed in the report: `gate.py test` exits 0 | `test_typescript_all_passed` |
| 7 | TypeScript, a test failed: `gate.py test` fails | `test_typescript_failure_fails` |
| 8 | TypeScript, a test file is missing from the report (excluded by config): fails and names the file | `test_typescript_test_file_not_run_fails` |
| 9 | TypeScript, a test is reported as skipped: fails and names the test | `test_typescript_skipped_test_fails` |
| 10 | TypeScript, the runner writes no report: fails and says to run `npm ci` | `test_typescript_runner_missing_fails` |
| 11 | Python, a root `conftest.py` deselects an approved test: fails and names it | `test_python_deselected_test_fails` |
| 12 | Python, a root `conftest.py` skips an approved test: fails and names it | `test_python_skipped_test_fails` |
| 13 | TypeScript repo, an approved folder holds `test_a.py`: `check` fails | `test_foreign_test_file_fails_check` |
| 14 | Lock off: the hook logs an edit to an approved `.test.ts` file | `test_hook_logs_typescript_edit` |
| 15 | Lock on: the hook blocks that edit, and the lock catches a changed `.test.ts` | `test_lock_covers_typescript_tests` |
| 16 | A PR that edits an approved `.test.ts` gets the "already approved" warning | `test_pr_check_flags_typescript_edit` |
| 17 | A PR that changes `vitest.config.ts` or a root `conftest.py` gets the runner-config warning | `test_pr_check_warns_on_runner_config` |
| 18 | The CI workflow sets up Node and runs `npm ci` only when `gate.py language` says `typescript` | `test_ci_sets_up_node_for_typescript` |
| 19 | `docs/examples/greet-ts/` has the change, a `.test.ts`, a `package.json` with Vitest, and `sdlc.toml` set to `typescript` | `test_typescript_example_ships` |
| 20 | `docs/sdlc.md` has a "Languages" section naming both languages and how to add one; `AGENTS.md` names the `language` setting | `test_docs_name_languages` |

## Decisions
Natu answered these on 2026-12-13, on a call.
1. **The "did it run" check applies to Python too.** Python and TypeScript behave the same
   way (sections 3 and 4). A Python repo whose config silently skips an approved test now
   fails. This is the one deliberate change to Python behaviour.
2. **Runner config changes only warn**, in both lock modes (section 4).
3. **The TypeScript example is checked once by hand** before merge, not in the template's
   CI. The output goes in the PR.
4. **Vitest runs with `--dir=tests/acceptance`** (section 3). Found in the hand check;
   Natu approved adding it to the spec on 2026-12-13, and keeping the step in
   `changes/0000-repo-init/plan.md` (section 8), though `pr-check` fails on this PR because
   0000 ships as a draft.

## Open questions
1. **Template tests.** `tests/sdlc/test_template.py` fails on this branch while this change
   folder exists. As decided in the intent, the folder comes out by hand at merge.
