# Intent: 0003-run-the-repo

Status: draft
<!-- draft -> approved: a human approves the intent and the spec together. -->
**Owner (human):** @
**Date:**

## Problem
An agent can call a change done when the tests pass, without ever using the repository as its user
would. The template asks for evidence, but only for commands and their output. A page that never
finishes loading, or a tool that installs with a file missing, can pass every gate. This affects the
owner who approves the pull request and the people who use the result.

## Outcome
- A pull request of any change that is not docs-only shows the repository running.
- `AGENTS.md` says what counts as evidence, for an app, a service, and a library or tool.
- The review policy blocks a pull request without it.
- Any agent can follow the rule, with whatever skill or script it likes, or with none.

## Out of scope
- How to run a repository. That belongs in a skill, which people add to their own agent.
- New setup steps, settings, gates or CI jobs. `scripts/gate.py`, `sdlc.toml`, the hook, the workflow
  and change `0000-repo-init` stay as they are.
- Bringing the rule into projects already made from the template.

## Constraints
- The rule names no skill, tool or product, because the template is public and serves every agent.
- No new dependencies.
