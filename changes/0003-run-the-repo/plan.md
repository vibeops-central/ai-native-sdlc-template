# Plan: 0003-run-the-repo

Keep this true. If the work drifts from the plan, update it in the same commit.

The edits are small and the spec quotes them, so they are on the branch before the spec is
approved, for the owner to read as a diff. If the owner changes the spec, change them to match.

## Steps
1. Write the acceptance tests in `tests/acceptance/0003-run-the-repo/`. See them fail.
2. `AGENTS.md`: the "Run the repo" section, and the sentence in step 4.
3. `0000-repo-init`: the spec, the plan and the setup test ask for the four blanks.
4. `docs/templates/spec.md`, `.github/pull_request_template.md` and `REVIEW.md`: the new lines.
5. `docs/sdlc.md`: two rows in the table, and the setup step.
6. `tests/sdlc/test_template.py`: fill in the blanks in `test_setup_done_passes`.
7. Run the gates, the acceptance tests and all the tests. Run the template from a clean checkout.
8. When it merges, as in PR 15: remove this folder, and move the acceptance tests to
   `tests/sdlc/test_run_the_repo.py`.

## Files touched
- `AGENTS.md`, `REVIEW.md`, `docs/sdlc.md`
- `docs/templates/spec.md`
- `.github/pull_request_template.md`
- `changes/0000-repo-init/spec.md`, `plan.md`
- `tests/acceptance/0000-repo-init/test_repo_init.py`
- `tests/acceptance/0003-run-the-repo/test_run_the_repo.py` (new)
- `tests/sdlc/test_template.py`

## Risks
- More to read for every agent: about 30 lines in `AGENTS.md`.
- The run itself is checked in review, not by CI. An agent can skip it, and the reviewer has to
  notice. A later change can have CI do the run.
- An agent may work out the expected result from the code it is testing. The spec table and the
  "Run" line in `REVIEW.md` are there for that.
