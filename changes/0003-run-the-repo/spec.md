# Spec: 0003-run-the-repo

Status: draft
Risk: higher
<!-- draft -> approved: the owner sets this here AND in intent.md. -->
<!-- Risk: higher, because this change edits the agent's rules. -->

## Behaviour
**1. `AGENTS.md`.** Step 4, Build, gets one more sentence: "Then run the repo end to end before you
open the PR (see "Run the repo")." This new section goes just before "Project-specific rules":

```markdown
## Run the repo

Filled in during setup. Every repository can be run. It can be more than one kind; run each.

- Kind: `<app with screens, service, library or command-line tool>`
- Run: `<the command that starts it or uses it, from a clean checkout>`
- Complete check: `<the command that runs every test>`
- Expected: `<where the expected results come from>`

| Kind | What a run is | Proof |
|---|---|---|
| App with screens | Start everything and open it as a person would | A picture of each feature |
| Service | Start it with what it depends on. Send real requests, and one bad one | The requests, the responses, and what it stored |
| Library or command-line tool | Install it as a new user would, and use it on a small real example | The output |

Before you open or update the PR of any change that is not docs-only:

1. Run the complete check.
2. Run the repo yourself, from a clean checkout of your branch. It is ready when it can do real
   work, not when a health check answers.
3. Compare each result the spec names with the expected one. Work out the expected one from the
   input data, as the spec says, never from the repo's own code.
4. Keep the proof of each feature the spec names, and look at it.
5. Put all of it under "Evidence" in the PR. If a step could not run, say which one and why, and
   don't call the change done.
```

**2. Setup.** The spec and plan of `0000-repo-init` ask the owner to fill in the four blanks. Its
acceptance tests fail while a blank is empty, or says "none", "n/a", "todo" or "tbd".

**3. `docs/templates/spec.md`.** This new section goes before "Acceptance tests":

```markdown
## What a run shows
Approving the spec approves how each result is worked out.

| Feature | Result, on the screen, in a response or in the output | How it is worked out from the input data |
|---|---|---|
| | | |
```

**4. The pull request template.** These lines are added under "Evidence":

```markdown
The run (see "Run the repo" in `AGENTS.md`):

- Complete check (passed, failed, skipped, time):
- Run with:
- Results (expected, shown, match or not):
- Proof, one per feature (a picture, the requests and responses, or the output):
- Did not run, and why:
```

**5. `REVIEW.md`.** The first line is added to "Block the PR", the second to "Check":

```markdown
- [ ] The PR does not show the repo running: no complete check, a result that does not match, or no
      proof of a feature the spec names. If a step could not run, the PR must say why, and the
      human approver must accept it.

- [ ] **Run:** open each picture, response or output. Is each expected result worked out the way the spec
      says, and not copied from the run?
```

**6. `docs/sdlc.md`.** The table "What is enforced, and what is advice" gets two rows. Setup says how
the repo is run: enforced in CI by the setup test. The repo was run before the PR: checked in
review. The setup steps on the same page name the four blanks.

**7. The template's own run.** `AGENTS.md` ships with the blanks empty, because each new project
fills them in. The template itself is run by a test: a fresh copy, the greet example built, the
gates passed, and its greeting printed.

## Edge cases
- **A repository of more than one kind:** each kind is run. An app with its own service gets
  pictures and requests.
- **A service that stores nothing:** the requests and responses are the proof.
- **A service whose real dependency can't be reached:** the run uses a stand-in, and the PR says so.
- **A new repository with no code yet:** the run is `python scripts/gate.py check` and
  `python scripts/gate.py test`. The first change that adds code replaces it.
- **A repository of documents only:** the run is what its README tells a new reader to do.
- **Only the new section is filled in:** setup still fails, because the owner must also add a
  project rule of their own.
- **An app, and the agent has no browser:** the pictures did not run. The PR says so.
- **A project made before this change:** nothing changes until it copies the rule in.

## What a run shows
Approving the spec approves how each result is worked out.

| Feature | Result, on the screen, in a response or in the output | How it is worked out from the input data |
|---|---|---|
| The template with the greet example built | The gates pass, and it prints `Hello, Ada!` | The greet spec: `Hello, <name>!`, with the name "Ada" |

## Acceptance tests
Each one maps to a test in `tests/acceptance/0003-run-the-repo/`.

| # | Given / when / then | Test |
|---|---|---|
| 1 | Given the template as shipped, `AGENTS.md` has "Run the repo" with four empty blanks | `test_ships_with_blanks` |
| 2 | Given setup is approved with the blanks empty, `gate.py test` fails and names the blank | `test_setup_fails_until_filled` |
| 3 | Given "none", "n/a", "todo" or "tbd" as an answer, setup fails | `test_none_is_refused` |
| 4 | Given one blank left empty, setup fails | `test_every_blank_is_needed` |
| 5 | Given all four filled in, setup passes for an app, a service, a library, and an app that is also a service | `test_each_kind_passes` |
| 6 | Given only this section filled in and no project rule, setup fails | `test_section_is_not_a_project_rule` |
| 7 | When `gate.py new` makes a change, its spec has "What a run shows" | `test_new_spec_has_section` |
| 8 | Given a fresh copy of the template with the greet example built, the gates pass and it prints "Hello, Ada!" | `test_template_itself_runs` |
| 9 | The PR template has the five evidence lines | `test_pr_template_asks_for_run` |
| 10 | `REVIEW.md` blocks a PR with no run, and has the reviewer open the proof | `test_review_blocks_missing_run` |
| 11 | `AGENTS.md` has the three kinds and the five steps, and the Build step points to them | `test_agents_has_the_steps` |

`test_setup_done_passes` in `tests/sdlc/test_template.py` fills in setup without the new blanks, so
it now fills them in too. None of its checks change.

## Open questions
- **Which changes need a run?** Proposal: every change that is not docs-only.
- **May a PR merge when a step could not run?** Proposal: yes, if it says why and the human
  approver accepts it.
- **Merging.** The branch is red for known reasons: this change folder exists, and the PR touches
  `0000-repo-init`, which stays `draft` in the template. Proposal: merge it by hand, as PR 15 was.
