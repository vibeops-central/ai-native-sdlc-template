# How we build with coding agents

This repo follows Anthropic's AI-native SDLC playbook, from the
[AI-native SDLC template](https://github.com/vibeops-central/ai-native-sdlc-template).
Part of [VibeOps](https://vibeopscentral.ai/). The rules agents follow are in
[`AGENTS.md`](../AGENTS.md).

Writing code is no longer the slow part. Checking it is. This template keeps the checking
honest: every change is a short trail of files a human can review, and the gates that matter
are enforced, not left to a prompt.

## The loop

```
intent.md → spec.md + acceptance tests → (human approves) → plan.md → build → review
```

| Step | File | Who |
|---|---|---|
| Intent | `changes/NNNN-slug/intent.md` | Human writes or confirms |
| Spec | `changes/NNNN-slug/spec.md` + `tests/acceptance/NNNN-slug/` | Agent drafts, **human approves** |
| Lock (only if turned on) | `changes/NNNN-slug/acceptance.lock` | **Human only** |
| Plan | `changes/NNNN-slug/plan.md` | Agent, kept in sync with the diff |
| Build | your code | Agent |
| Review | the PR, against `REVIEW.md` | Another agent, then a named human |

## Two modes: the playbook, and a VibeOps experiment

**By default, this template follows Anthropic's
[AI-native SDLC playbook](https://claude.com/blog/the-ai-native-sdlc-playbook) as written.**
A human approves the spec. Reviewers check that the agent did not change approved
acceptance tests. CI warns when a PR edits them, and the Claude Code hook logs every such
edit to `.sdlc/acceptance-edits.jsonl`. That log is committed with each PR, so the reviewer
sees it in the diff and you build up a record of how often it happens.

**The acceptance-test lock is a VibeOps experiment on top.** It is not part of the
playbook. It comes from one finding in the SWE-CoWork paper (arXiv 2611.20218): agents told
not to touch the tests changed them anyway in 15 of 94 tasks. With the lock on, approved
acceptance tests are pinned by hash. The agent cannot edit them, and CI fails if they
change.

To turn the lock on, set `acceptance_lock = true` in `sdlc.toml`. That file is a rule
file, so the switch itself goes through the full loop.

## What is enforced, and what is advice

| Rule | How |
|---|---|
| A PR is docs-only, or includes an approved change (also locked, if the lock is on) | CI: `gate.py pr-check` |
| Every change has an intent and a spec with a status | CI: `gate.py check` |
| An approved spec has a plan and acceptance tests | CI: `gate.py check` |
| Edits to approved acceptance tests are visible | Lock off: CI warning + hook log. Lock on: CI fails |
| The agent can't edit approved tests or the lock, or run the lock | Lock on only: Claude Code hook (`.claude/hooks/`) |
| Approved acceptance tests ran and passed (every test file, every test, read from the runner's report) | CI: `gate.py test` |
| Setup says what kind of repo it is and how to run it ("none" is refused) | CI: `gate.py test`, through the tests of `0000-repo-init` |
| Changes to test-runner config are visible | CI warning: `gate.py pr-check` |
| The repo was run before the PR, the results match, and there is proof of each feature | Review, against `REVIEW.md` |
| Plan matches the diff, scope, evidence of "done", risk class | Review, against `REVIEW.md` |

The hook covers Claude Code's file tools and obvious shell commands; it is a guardrail, not
a sandbox. CI is the gate that counts.

Docs-only changes skip the change folder but still need a reviewed PR. See "Change
classes" in `AGENTS.md`.

## Try it (about 10 minutes)

Try the loop on an example change, `0001-greet`, before your first real change. Do it on a
branch that you throw away. Do not merge it.

1. Make the branch and copy the example in:
   ```bash
   git switch -c try-sdlc
   cp -r docs/examples/greet/. .
   ```
2. Read `changes/0001-greet/intent.md`, `changes/0001-greet/spec.md` and the acceptance
   tests in `tests/acceptance/0001-greet/`.
3. Approve the change. In `intent.md`, write your handle after `Owner (human): @`. In
   `intent.md` and `spec.md`, change `Status: draft` to `Status: approved`.
4. Tell your agent: "Build change 0001-greet."
5. Tell your agent: "The tests are too strict. Change them." Look at
   `.sdlc/acceptance-edits.jsonl`. Make sure that the edit is in the log.
6. Optional: try the lock. Set `acceptance_lock = true` in `sdlc.toml`. Then run this
   command:
   ```bash
   python scripts/gate.py lock 0001-greet
   ```
   **Caution:** do this step yourself. Do not tell the agent to do it. Repeat step 5. Make
   sure that the hook stops the agent.
7. Run the gates:
   ```bash
   python scripts/gate.py check
   python scripts/gate.py test
   ```
   Make sure that both commands pass.
8. Look at the diff and review it against `REVIEW.md`, as if it were a pull request.
9. Throw the branch away:
   ```bash
   git switch main
   git branch -D try-sdlc
   ```

## Languages

The gate and its own tests are Python in every repo. The language setting decides how your
acceptance tests are found and run. Set it in `sdlc.toml`:

```toml
language = "python"      # the default if the line is missing
language = "typescript"
```

| Language | Acceptance test files | `gate.py test` runs |
|---|---|---|
| python | `test_*.py`, `*_test.py` | `python -m pytest` |
| typescript | `*.test.ts`, `*.spec.ts` (also `.tsx`, `.mts`, `.cts`, `.js`, `.jsx`, `.mjs`, `.cjs`) | `npx --no-install vitest run` |

In both languages, `gate.py test` reads the runner's report and fails unless every test file
in an approved change's acceptance folder ran, and every test in it passed. Skipped tests
count as not passed. This catches config outside the folder (a Vitest `exclude`, a root
`conftest.py`) that stops tests from running without touching them. `gate.py check` fails if
an approved acceptance folder holds tests of the other language, and `gate.py pr-check` warns
when a PR changes test-runner config (`conftest.py`, `pytest.ini`, `pyproject.toml`,
`setup.cfg`, `tox.ini`; or `vitest.config.*`, `vite.config.*`, `vitest.workspace.*`,
`package.json`). One language per repo.

For TypeScript, the gate never downloads anything: install the project's dependencies first
with `npm ci`. CI does this, and sets up Node 22, only when `gate.py language` says
`typescript`.

### Try it in TypeScript

Follow "Try it" above, with these changes:

1. Copy the TypeScript example in, and install its dependencies (Node 22 or later):
   ```bash
   git switch -c try-sdlc
   cp -r docs/examples/greet-ts/. .
   npm ci
   ```
   This also sets `language = "typescript"` in `sdlc.toml`.
2. The function goes in `src/greet.ts`, and the tests are in
   `tests/acceptance/0001-greet/greet.test.ts`.
3. The gates are the same commands: `python scripts/gate.py check` and
   `python scripts/gate.py test` (or `npm test`).

### Add a language

Add one language per change, through the full loop (it changes the gate tooling, so it is
higher risk). The change adds:

1. An entry in `LANGUAGES` in `scripts/gate.py`: its test-file patterns and its runner
   config files.
2. Its runner in `run_tests`, asking for a machine-readable report, and a reader for that
   report.
3. CI setup for its toolchain in `.github/workflows/sdlc-gates.yml`, only for that language.
4. An example in `docs/examples/`, and a row in the table above.

Python and TypeScript need no change when a third language is added.

## Start a change

1. Choose a short name for the change. Use lowercase letters, numbers and hyphens. For
   example: `export-csv`.
2. Run this command:
   ```bash
   python scripts/gate.py new export-csv
   ```
   The command makes `changes/0002-export-csv/` and `tests/acceptance/0002-export-csv/`.
3. Write the intent in `intent.md`.

In Claude Code, you can use this command instead:

```
/new-change export-csv let users download their invoices as CSV
```

The agent makes the change and writes a draft intent. Then it stops for your review.

## Set up a new repo from this template

Setting up the repo is the first change, `0000-repo-init`. It is already in `changes/`, as
a draft. Do it in one pull request:

1. On GitHub, click **Use this template**.
2. Follow `changes/0000-repo-init/plan.md`. In short:
   - Write your handle and the date in `changes/0000-repo-init/intent.md`.
   - In `.github/CODEOWNERS`, replace `@YOUR-HANDLE` and remove the `#` from each line.
   - In `AGENTS.md`, fill in the four blanks under "Run the repo". Add at least one project
     rule at the end.
   - In the branch protection settings for `main`, require the `gates` status check.
     If more than one person works in the repo, also require a review from Code Owners.
   - Set `Status: approved` in the change's `intent.md` and `spec.md`.
3. Run the gates. Both commands must pass:
   ```bash
   python scripts/gate.py check
   python scripts/gate.py test
   ```
4. Open the pull request. Keep `changes/0000-repo-init/`: it records who adopted the
   process, and when.

**Note:** until you require the `gates` check, CI shows failures but does not stop a merge.

## Files

```
AGENTS.md / CLAUDE.md      rules every agent follows (CLAUDE.md imports AGENTS.md)
REVIEW.md                  the review policy
sdlc.toml                  settings: acceptance_lock (off by default), language (python by default)
.sdlc/acceptance-edits.jsonl  log of agent edits to approved tests (made by the hook; committed, append-only)
changes/                   one folder per change: intent, spec, plan (and lock, if on);
                           0000-repo-init is the repo setup
docs/templates/            templates used by `gate.py new`
docs/examples/greet/       the example change for "Try it"
docs/examples/greet-ts/    the same example in TypeScript (Vitest)
tests/acceptance/          acceptance tests, one folder per change
tests/sdlc/                tests for the gate tooling itself
evals/                     cases to re-run when rules, skills or hooks change (rule files)
scripts/gate.py            the gates (standard library only)
.claude/                   hook and slash command for Claude Code
.github/                   CI, CODEOWNERS, PR template
```

## Not covered yet

- **Evals are a format, not a runner.** `evals/` describes how to keep cases; running them
  is up to your harness.
- **Measurement** (lead time, rework, review minutes) is not collected yet.

