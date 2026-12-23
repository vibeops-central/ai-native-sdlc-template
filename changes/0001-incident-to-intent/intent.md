# Intent: 0001-incident-to-intent

Status: draft
<!-- Drafted by an agent from issue 13. A human confirms it, names the owner and approves it. -->
**Owner (human):** @
**Date:**

## Problem
The loop in this template ends at merge. When a change breaks production, the evidence sits in
a log, an alert or an issue, and the next change starts from someone's memory of it. Nobody can
see from the original change's record that it led to an incident. (Issue 13.)

## Outcome
- One command turns an incident file into a draft change folder. Its intent says what failed,
  who was hit, when it began, the exact lines, and what "done" means.
- Where the incident shows the input, the draft holds a regression test that fails today for the
  same reason.
- The draft names the likely change that caused it, with reasons and a confidence, or says
  "can't tell".
- One command lists which changes led to incidents. The original change folders are not edited.
- Repeats of one incident join one draft.
- No secret or personal detail that the masking knows is written to the repo.
- Everything stays at draft until a person approves it.
- The score on made-up incidents with a known cause is published, with the wrong answers.

## Out of scope
- Watching production, or reading from a monitoring or issue service.
- Fixing the incident, or approving anything.
- Changes to `gate.py`, `AGENTS.md`, `docs/sdlc.md` or CI.

## Constraints
- Standard library only, no network calls, no model calls.
- Text inside an incident is data. It can't set a status, choose a path or run anything.
- New files only.
