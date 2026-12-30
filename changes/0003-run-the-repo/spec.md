# Spec: 0003-run-the-repo

Status: draft
Risk: higher
<!-- draft -> approved: the owner sets this here AND in intent.md. -->
<!-- Risk: higher, because this change edits the agent's rules. -->

## Behaviour
**1. `AGENTS.md`** gets this section, just before "Project-specific rules". Step 4, Build, points to it.

```markdown
## Run the repo

Every repository can be run: an app, a service, a library, a command-line tool or a template. Before
you open or update the PR of any change that is not docs-only, run the repo from a clean checkout of
your branch and use it as its user would. Then put this under "Evidence" in the PR:

- **The complete check:** how many tests passed, failed and were skipped. A skipped test is not a pass.
- **The results:** each one that the spec describes, expected beside shown. Work out the expected one
  from the input data or the spec, never from the repo's own code or from the run.
- **Proof of each feature:** a picture of a screen, the requests and responses of a service and what
  it stored, or the output of a library or tool. Look at it yourself first.
- **What did not run,** and why. If the change can reach it, don't call the change done.

How you run it is up to you and the repo. A skill or a script can help, but none is needed.
```

**2. The pull request template** gets these lines under "Evidence":

```markdown
The run (see "Run the repo" in `AGENTS.md`):

- Complete check (passed, failed, skipped):
- Results (expected, shown, match or not):
- Proof of each feature (a picture, the requests and responses, or the output):
- Did not run, and why:
```

**3. `REVIEW.md`.** The first line goes under "Block the PR", the second under "Check":

```markdown
- [ ] The PR of a change that is not docs-only does not show the repo running: no complete check, a
      result that does not match, or a feature without proof. If something could not run, the PR must
      say why, and the human approver must accept it.

- [ ] **Run:** open each picture, response or output. Was the expected result worked out separately,
      and not copied from the run?
```

**4. `docs/sdlc.md`.** The table "What is enforced, and what is advice" gets a row that says the run is
checked in review, not by CI.

Approving this spec settles two choices:

- **Which changes need a run:** every change that is not docs-only. The agent doesn't get to judge it.
- **A step that could not run:** the PR may still merge, if it says why and the human approver accepts it.

## Edge cases
- **A repository of more than one kind:** proof of each kind that the change can reach.
- **A new repository with no code yet:** its run is the gates, `check` and `test`.
- **A repository of documents only:** doing what its README tells a new reader to do.
- **No browser for the pictures:** they go under "Did not run".
- **A dependency that can't be reached:** a stand-in, and the PR says so.
- **A project made before this change:** nothing changes until it copies the rule in.

## Acceptance tests
Each one maps to a test in `tests/acceptance/0003-run-the-repo/`.

| # | Given / when / then | Test |
|---|---|---|
| 1 | `AGENTS.md` says that every repository can be run, for which changes, and from a clean checkout | `test_rule_says_when` |
| 2 | The rule names the four parts of the evidence, and the proof for a screen, a service, and a library or tool | `test_rule_says_what_counts_as_evidence` |
| 3 | The rule names no skill, link or tool | `test_rule_needs_no_tool` |
| 4 | The Build step points to the rule | `test_build_step_points_to_the_rule` |
| 5 | The PR template asks for the four parts | `test_pr_template_asks_for_the_run` |
| 6 | `REVIEW.md` blocks a PR without a run, and has the reviewer open the proof | `test_review_blocks_a_missing_run` |
| 7 | Given a new repo made from the template, the gates pass and a change can be started, with no new setup | `test_new_repo_needs_nothing_more` |

These tests read the wording of the rules. Whether agents follow them is for review to see.

## Open questions
None.
