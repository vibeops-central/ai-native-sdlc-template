# Plan: 0003-run-the-repo

Keep this true. If the work drifts from the plan, update it in the same commit.

The edits are on the branch before the spec is approved, because the spec quotes them and a diff is
easier to judge. If the owner changes the spec, change them to match.

## Steps
1. Write the acceptance tests in `tests/acceptance/0003-run-the-repo/`. See them fail.
2. `AGENTS.md`: the "Run the repo" section, and the pointer in step 4.
3. `.github/pull_request_template.md` and `REVIEW.md`: the new lines.
4. `docs/sdlc.md`: one row in the table.
5. Run the gates, the acceptance tests and all the tests.
6. To merge, as in PR 15: remove this folder, and move the tests to `tests/sdlc/test_run_the_repo.py`.
   Two tests in `tests/sdlc/test_template.py` expect only change 0000, and fail until then.

The first version of this change also had four blanks to fill in during setup, a table in the spec
template, and steps for running each kind of repository. The owner moved the how-to into a skill, so
those are gone.

## Files touched
- `AGENTS.md`, `REVIEW.md`, `docs/sdlc.md`, `.github/pull_request_template.md`
- `tests/acceptance/0003-run-the-repo/test_run_the_repo.py` (new)

## Risks
- The run is checked in review, not by CI. An agent can skip it, and the reviewer has to notice.
- An agent may take the expected result from the code it is testing. The "Run" line in `REVIEW.md` is
  there for that.
