# Spec: 0001-incident-to-intent

Status: draft
Risk: higher
<!-- draft -> approved (a human sets this here AND in intent.md; if sdlc.toml turns the lock on, they also run `python scripts/gate.py lock 0001-incident-to-intent`) -> done -->
<!-- Risk: higher, because this is gate tooling and it reads text that may hold personal data. -->

## Behaviour
1. `python scripts/incident.py from <file>` reads a log, a stack trace, an alert in JSON or an
   issue in markdown. It masks secrets and personal details before it does anything else.
2. It finds the failing code, the error, the first time and who was hit.
3. It looks at commits that went live in the 14 days before the incident (`--days` changes this).
   A commit's date is the day it reached the main branch, not the day it was written.
4. It gives points for reasons: the commit changed the failing line, a line that runs before it,
   a function whose result it uses, or a name in the error. Timing and touching the same file
   add a little, and are never enough alone. Commits that only changed layout are skipped. So are
   edits to the failing line that left alone the part that failed, and edits above it that set
   nothing it uses.
5. It names a commit only with a direct reason, enough points and a clear lead. Otherwise it
   says "can't tell" and lists leads.
6. It makes a change folder through `gate.py new`, with `intent.md` at draft, `incident.json`
   (the record) and `evidence.md` (every report). Where it can, it adds a regression test.
7. The same error in the same place, or the same likely cause, joins the existing draft.
   `intent.md` is not touched, because a person may have edited it.
8. `try <change>` runs the drafted test in a throwaway copy and says whether it fails with the
   same error. A person starts it. `from` never runs the repo's code.
9. `links [<change>]` lists which changes led to incidents, read from the incident folders.
10. `view --out <file>` writes one page: change, merge, incident, next intent.

## Edge cases
- The file is empty, over 5 MB or not UTF-8: it stops with a reason, or reads what it can.
- The incident gives no time: timing is not used, and the intent says so. A commit is named only if
  it wrote the failing line, because any other could be the fix, made afterwards.
- The time has no zone: it is read as UTC and the intent says so. A commit that may not have been
  live yet is not named, and if commits went live in the 12 hours after, it says "can't tell".
- The error is about the network, a time limit, another service, the disk, memory or a certificate: only a name from the error
  in the diff can point to a commit.
- The trace's line does not match the repo: it says the running code may differ.
- The incident comes back after its change is `done`: a new change starts, and says so.
- The incident holds `Status: approved`, an owner line, a code fence, a path or a command: it is
  quoted behind a line number, and folder names come from the repo's own function names or a hash.
- The file is JSON on one very long line: it is laid out with one field to a line, and says so.
- The clone is shallow: it says that older history is missing.

## Acceptance tests
Each one maps to a test in `tests/acceptance/0001-incident-to-intent/`.

| # | Given / when / then | Test |
|---|---|---|
| 1 | Given a trace, `from` drafts an intent with the problem, who, when, exact lines and "done", at draft, with no owner | `test_drafts_an_intent_from_a_trace` |
| 2 | Given a trace and a logged input, the drafted test fails today with the same error | `test_regression_test_reproduces_it` |
| 3 | Given a change that broke the failing line, it is named with reasons, and `links` shows it, with its folder unchanged | `test_names_the_cause_and_links_back` |
| 4 | Given a refused connection and no related change, it says "can't tell" | `test_says_cant_tell` |
| 5 | Given the same incident twice, one change folder holds both | `test_repeats_join_one_intent` |
| 6 | Given secrets and personal details, none reach a file or the screen | `test_masks_before_writing` |
| 7 | Given an incident that tries to set a status, an owner, a path and a command, none take effect | `test_hostile_text_stays_text` |

## Open questions
- **Known clash.** Two tests in `tests/sdlc/test_template.py` say that the template ships only
  change 0000. Any change folder on main breaks them, this one too. A human decides: remove the
  folder at merge, or change those tests in another change.
- **Where the test goes.** The drafted regression test sits in `tests/acceptance/<change>/`. It is
  a draft until the spec is approved, as with any acceptance test. Is that the right home?
- **Confidence.** The words come from fixed points, not from measured rates. Should "high" be
  hidden until there is a record of real incidents?
- **Masking.** It knows common shapes. A name in the middle of a sentence gets through. Should a
  person confirm the masked text before the first write? Today the draft starts with a line that
  tells them to read it before they share it, and names the lines that masking was not sure about.
- **Joining by cause.** Two different errors with the same likely cause join one draft. If the
  cause is a wrong guess, unrelated incidents end up together.
