# Plan: 0001-incident-to-intent

Keep this true. If the work drifts from the plan, update it in the same commit.

This is a prototype. The code was built before the spec was approved, so a person can judge the
idea by using it. Approving the spec still comes first if it is to be merged.

## Steps
1. `tests/sdlc/incident_samples.py`: twelve made-up repos, each with one incident whose cause is known.
2. `scripts/incident.py`: masking, reading, finding the cause, drafting, joining, links and the page.
3. Commit the rules for naming a cause. Only then write ten harder incidents, and publish that first score.
4. Fix what the first score showed, and publish the second score as tuned.
5. Write leak samples and ten incidents with harmless edits, then change the masking and the rules.
   Score eight more incidents and forty more lines written afterwards, once.
6. `tests/sdlc/test_incident.py` and the acceptance tests, with hostile input.
7. `docs/examples/incident-to-intent/`: how to judge it, example incidents, results and the page.

## Files touched
- `scripts/incident.py` (new)
- `tests/sdlc/incident_samples.py`, `tests/sdlc/leak_samples.py`, `tests/sdlc/test_incident.py` (new)
- `tests/acceptance/0001-incident-to-intent/` (new)
- `docs/examples/incident-to-intent/` (new)
- `changes/0001-incident-to-intent/` (new)

## Risks
- **A wrong cause, stated with confidence.** The reasons are always shown, it says that it is a
  guess, and the published score includes the wrong answers.
- **A secret gets through the masking.** Tests cover the shapes it knows. The repo's own secret
  scanning still has to run.
- **Incident text steers an agent that reads the draft.** The text is quoted, numbered and marked
  as data. That lowers the risk. It does not remove it.
