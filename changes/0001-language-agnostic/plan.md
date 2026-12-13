# Plan: 0001-language-agnostic

Keep this true. If the work drifts from the plan, update it in the same commit.

Status: approved
<!-- Approved by Natu (@nlauchande) on 2026-12-13, on a call, with his go-ahead to build
     (including the one-time Vitest download in the agent's sandbox for step 8). Claude set
     this line on his instruction. The gate does not read a plan's status. -->

## Steps
Each step ends with `python scripts/gate.py check` and the acceptance tests it targets
(numbers are rows in spec.md). One commit per step.

1. **Language setting** (tests 1–4). In `scripts/gate.py`, add one `LANGUAGES` table:
   for each language its test-file patterns, its runner command and its runner-config files.
   Read `sdlc.toml` once: missing key means `python`; unknown value or unparsable file is an
   error that `check`, `test`, `pr-check` and the new `language` command report (after the
   `Mode:` line). `lock_enabled()` keeps its current behaviour. Set `language = "python"`,
   with a comment, in `sdlc.toml`.
2. **Wrong-language test files** (test 13). `check_change` fails an approved change whose
   acceptance folder holds test files of another supported language.
3. **Run, then prove it ran** (tests 5–12). Split `cmd_test` into: pick the approved
   folders, run the language's runner with a report in a temporary folder, then check the
   report. Python: `-o junit_family=xunit1 --junitxml`, read with `xml.etree`, and compare
   with `test_*` names found by `ast`. TypeScript: `npx --no-install vitest run
   --reporter=json --outputFile`, read with `json`. Fail on a missing file, a missing test,
   or any result other than passed, naming the change, file and test. Missing runner or
   report: say to run `npm ci`.
4. **Config warning** (test 17). `cmd_pr_check` warns, in both lock modes, when the PR
   changes a runner-config file from the `LANGUAGES` table. Tests 14–16 already pass; keep
   them green.
5. **CI** (test 18). In `.github/workflows/sdlc-gates.yml`, add a step `id: lang` that
   writes `python scripts/gate.py language` to `$GITHUB_OUTPUT`, then `actions/setup-node@v4`
   (Node 22) and `npm ci`, both with `if: steps.lang.outputs.language == 'typescript'`.
6. **TypeScript example** (test 19). Add `docs/examples/greet-ts/`: `changes/0001-greet/`
   (intent, spec, plan, as drafts, for `src/greet.ts`), `tests/acceptance/0001-greet/
   greet.test.ts` (the same four behaviours as the Python example), `package.json` (Vitest
   and TypeScript as dev dependencies, pinned to a major version, and a `test` script) and
   `sdlc.toml` (`language = "typescript"`).
7. **Docs** (test 20). `docs/sdlc.md`: a "Languages" section (supported languages, how to
   set one, a TypeScript "Try it", "Add a language"), and greet-ts in the Files list.
   `AGENTS.md`: the `language` setting and what `gate.py test` runs. `REVIEW.md`: a "Check"
   line for runner-config warnings. `changes/0000-repo-init/plan.md`: a step to set
   `language`. `README.md`: no change unless its command list needs the language.
8. **Hand check of the example** (Decision 3). On a throwaway copy: copy greet-ts in,
   `npm ci`, approve 0001-greet, write `src/greet.ts`, run `gate.py check` and
   `gate.py test`, then hide a test with a Vitest `exclude` and show the gate fails. Paste
   the output in the PR. Nothing from this copy is committed.
9. **Evidence.** Run `gate.py check`, `gate.py test`, `gate.py pr-check origin/main` and
   `python -m pytest`, and paste the output in the PR. Expected: all pass except the two
   `test_template.py` cases while this change folder exists (see the intent).

## How the build went (13 Dec 2026)
- Steps 2 and 3 landed in one commit; a follow-up commit adds a message when the runner exits
  non-zero although every reported test passed.
- **Vitest needs `--dir=tests/acceptance`.** In the hand check (step 8), Vitest treated the
  folder argument as a substring filter, so it also ran the example's own copy under
  `docs/examples/greet-ts/tests/acceptance/0001-greet/`, which failed. The gate now adds
  `--dir=tests/acceptance` to the spec's command. Acceptance tests are unchanged and pass.
  This is an open question for Natu (below), in its own commit so it is easy to drop.
- The example also ships `package-lock.json`, because `npm ci` needs one, and `.gitignore`
  now ignores `node_modules/`. Neither was in the file list.
- `npx --no-install` works with npm 10.9.9 (Vitest 5.1.2, Node 22.23.5). Both report formats
  matched the plan: pytest's xunit1 report carries `file`, and Vitest names files by
  absolute path.
- `tests/sdlc/test_template.py` has three failing cases on this branch, not two:
  `test_setup_done_passes` also fails, because the approved 0001 tests are copied into its
  throwaway repo without `pyproject.toml`. It was already failing before the build. All 69
  pass on a copy with this change folder removed, as planned for merge.

## Open questions
1. **Spec amendment:** may the spec's TypeScript command in section 3 read
   `npx --no-install vitest run --reporter=json --outputFile=<temp file> --dir=tests/acceptance <folders>`?
2. **`pr-check` fails on this PR** with `0000-repo-init: spec is draft; a human must approve
   it`, because section 8 of the spec adds a step to `changes/0000-repo-init/plan.md`, and
   the template ships 0000 as a draft on purpose. PR #5, which added 0000, failed the same
   check and was merged anyway. Keep the step (and merge past this check, as with #5), or
   drop it from this change (a spec change)?

## Files touched
- `scripts/gate.py` (steps 1–4)
- `sdlc.toml` (step 1)
- `.github/workflows/sdlc-gates.yml` (step 5)
- `docs/examples/greet-ts/` (new, step 6, including `package-lock.json`)
- `.gitignore` (`node_modules/`, step 6)
- `docs/sdlc.md`, `AGENTS.md`, `REVIEW.md`, `changes/0000-repo-init/plan.md` (step 7)
- `changes/0001-language-agnostic/plan.md` (kept true as the work goes)

Not touched: `.claude/hooks/protect_acceptance.py` (it already works by path), the
approved acceptance tests of this change, and `tests/sdlc/` assertions.

## Risks
- **Report formats.** pytest's `xunit1` report must carry the `file` attribute, and Vitest's
  JSON report must name files by absolute path. Both are checked in step 8 against real
  runners; if one differs, the plan and code adapt, and the spec's tests stay as they are.
- **`npx --no-install`** is an older npm flag. If npm 10 rejects it, the spec's command has
  to change, which means going back to Natu, because test 5 checks those arguments.
- **Python repos get stricter.** A repo whose config quietly skips an approved test now
  fails `gate.py test` (Decision 1). The PR says so.
- **Size.** `gate.py` grows from about 360 lines to about 500. It stays standard library.
- **Network.** Step 8 downloads Vitest from npm once, in the agent's sandbox only. The gate
  itself never downloads anything.
