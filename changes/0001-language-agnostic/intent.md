# Intent: 0001-language-agnostic

Status: approved
<!-- Approved by Natu (@nlauchande) on 2026-12-13, on a call. Claude set this line on his
     instruction. The spec is still a draft and needs its own approval. -->
**Owner (human):** @nlauchande
**Date:** 2026-12-13

<!-- Class: higher risk. This change edits the gate tooling (scripts/gate.py), sdlc.toml,
     the CI workflow and the agent's rules (AGENTS.md, docs/templates/). AGENTS.md lists
     the gate tooling and the agent's rules as higher risk, so the spec will say
     `Risk: higher` and a second human or tech lead approves it. -->

## Problem
The template works only for Python projects. `gate.py test` runs the approved acceptance
tests with pytest, CI installs only Python and pytest, and `pyproject.toml`, the `0001-greet`
example and the docs all assume Python. A project in any other language, such as
TypeScript, cannot use the template as it is.

Python only was a deliberate choice: it kept the gate simple, and it meant the gate knew how
approved acceptance tests run, so they could not stop running unnoticed. This change reverses
that choice, so it has to keep that guarantee for every supported language.

This is for the owner of any repo made from the template that is not written in Python, and
for the agents and reviewers who work in it.

## Outcome
- A repo states its language in one place, `sdlc.toml`. Two languages are supported:
  `python` (the default) and `typescript`.
- With no language set, or `python`, the template behaves exactly as it does today. The
  existing tests in `tests/sdlc/` pass without changes to their assertions.
- With `typescript`, `python scripts/gate.py test` runs the acceptance tests of approved
  changes with the project's TypeScript test runner (Vitest in the example). It fails if any
  of them fails, and it fails if an approved change's tests did not run at all.
- A language the template does not support makes `gate.py check` fail with a message that
  names the supported languages. It never falls back to Python silently.
- The lock, the edit log, the Claude Code hook and `gate.py pr-check` treat TypeScript
  acceptance tests in `tests/acceptance/<change>/` the same way they treat Python ones, and
  tests in `tests/sdlc/` prove it.
- CI installs what the chosen language needs (Node for TypeScript) and runs the same gates.
- A TypeScript version of the greet example lets someone try the loop in about 10 minutes,
  as the Python one does.
- `docs/sdlc.md` and `AGENTS.md` say which languages are supported and how to add the next
  one, as one change per language.

## Out of scope
- Any language other than Python and TypeScript. Each one is a later change of its own.
- Repos that mix languages. A repo has one language.
- Rewriting `gate.py` or the hook in another language. A TypeScript repo still needs
  Python 3.11+ for the tooling.
- A gate for plan approval (a gap against the playbook), and the other open issues
  (#6 to #14), including guardrails for agents other than Claude Code (#11).

## Constraints
- `gate.py` and the hook stay standard-library Python. No new Python dependencies. Node
  packages appear only in the TypeScript example, never in the gate.
- No approved acceptance tests change. The tests for the gate tooling stay in Python.
- An approved acceptance test must not be able to stop running without the gate noticing,
  for example through a test-runner config file outside the acceptance folder. The spec
  must say how the gate checks this for each language.
- Adding a third language later must need no change to how Python or TypeScript work.
- The template ships with only `changes/0000-repo-init/`. This change's folder is removed by
  hand when the PR merges, as in PR #3. The `gate.py close` step from issue #9 is left for a
  later change. Until then, the two template tests that expect only 0000 fail on this branch.
