# Intent: 0003-run-the-repo

Status: draft
<!-- draft -> approved: a human approves the intent and the spec together. -->
**Owner (human):** @
**Date:**

## Problem
An agent can call a change done when the tests pass, without ever running the repository as a
user would. The template asks for evidence, but only for commands and their output. A page that
never finishes loading, or a tool that installs with a file missing, can pass every gate. This
affects the owner who approves the pull request and the people who use the result.

## Outcome
- Every repository made from the template says in one place what kind it is and how it is run: an
  app with screens, a service, a library or a command-line tool, or more than one of these. There
  is no way to opt out.
- An agent runs the complete check, runs the repo from a clean checkout, confirms the results and
  keeps proof before it opens or updates a pull request.
- The person who approves a spec also approves how each result is worked out.
- The pull request shows the results, expected against shown, and proof of each feature: a picture
  for a screen, the requests, responses and stored data for a service, and the output for a library
  or tool. The review policy blocks it when they are missing.
- The template repository itself is run in this change's tests, with the greet example.

## Out of scope
- GitHub running each project's repo. That is a later change.
- A new setting in `sdlc.toml`, and any change to `scripts/gate.py`, the hook or the workflow.
- Settings for cloud environments. They go in a docs page.
- Bringing the rule into projects already made from the template.

## Constraints
- The rule works for any coding agent, so it lives in `AGENTS.md` and not in a Claude Code skill.
- No new dependencies.
- The template ships with only `changes/0000-repo-init/`. This folder is removed by hand when the
  pull request merges. Until then, the template tests that expect only 0000 fail on the branch.
