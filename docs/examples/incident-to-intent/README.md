# Incident to intent

`scripts/incident.py` turns a log, a stack trace, an alert or an exported issue into a draft
change folder: what failed, who was hit, the exact lines, a regression test where it can, and
the change that likely caused it. It is a prototype for issue 13, and a person still confirms
everything.

## Judge it in five minutes

You need git and Python with pytest. Everything runs in a throwaway folder.

```bash
python tests/sdlc/incident_samples.py demo /tmp/loop
cd /tmp/loop
python scripts/incident.py from incidents/invoice.log
```

1. Open `changes/0006-incident-invoice-total/intent.md`. Is it a better start than a blank
   file? Look for the masked email, the reasons for the cause, and the status, still draft.
2. Run `python scripts/incident.py try 0006-incident-invoice-total`. The drafted test should fail
   with `KeyError`, the same as the incident.
3. Run `python scripts/incident.py from incidents/invoice-again.log`. It should join the same
   draft and not make a second one.
4. Run `python scripts/incident.py from incidents/refused.log`. The payment provider was down, so
   it should say "can't tell" and not blame a commit.
5. Run `python scripts/incident.py links`, then `python scripts/incident.py view --out loop.html`
   and open the page. A ready copy is [`loop.html`](loop.html).

Then read the wrong answers in [`results.md`](results.md). To score it again, run
`python tests/sdlc/incident_samples.py score` from this repo. That takes one to three minutes.

## How often it is right

| Made-up incidents | Right | Wrong | Can't tell |
|---|---|---|---|
| 12 used while building it | 12 | 0 | 0 |
| 10 harder ones, first run, rules frozen before they were written | 3 | 2 | 5 |
| The same 10 after three fixes | 5 | 1 | 4 |

Trust the middle row. The first and last rows are scores on incidents that the rules were
adjusted to. On the 10 harder ones, simply naming the last merge got 6 right and 4 wrong. The
script is wrong less often, but it answers less often too. One person wrote both the incidents
and the rules, so real incidents will be harder still.

## What is real and what is made up

- Real: the script, the git history search, the masking, and the tests. The Python stack traces
  come from running broken sample code.
- Made up: the shop, its history, the people, the orders and every incident. The web framework
  line in each trace is a stand-in.
- No model is called anywhere. The cause comes from fixed rules in `POINTS`.

## What doesn't work yet

- It is fooled when another, harmless commit changed the failing line. It named the wrong commit
  with "medium" confidence, and that is still so.
- It can't follow a cause into another language, a config value, or a slow page with no error.
- Only Python gets a regression test, and only for plain functions whose input is in the log. It
  drafted one for 5 of the first 12 incidents and 1 of the 10 harder ones.
- Traces in Python and JavaScript are tested. Other languages go through a general pattern that
  nobody has tried on real traces.
- Masking knows common shapes. A name in the middle of a sentence gets through. So does a secret
  with no key beside it: "password is x", a list of tokens, or a `name:` line followed by a `value:` line.
- If the incident has no time, or a time with no zone, it names a commit only when that commit wrote
  the failing line or is clearly old enough. Otherwise it says "can't tell" and why.
- An alert whose JSON is one line of over 2,000 characters is read as plain text, so its fields are lost.
- Two tests in `tests/sdlc/test_template.py` fail while any change folder besides 0000 is on the
  branch. See the open questions in `changes/0001-incident-to-intent/spec.md`.
- The page has not been looked at in a browser. None was installed where it was built.

## Best next steps

1. Run it on ten real past incidents whose cause is known. That decides whether to keep it.
2. Use the drafted test to check the cause: run it before and after each suspect commit, and name
   the commit where it starts to fail. That would have caught the wrong answer above.
3. Let `gate.py check` print the links, so a reviewer sees that a change once led to an incident.

## Suggested later (existing files, not changed here)

- `docs/sdlc.md`: a short "When production breaks" step after review.
- `.claude/commands/`: a `/from-incident` command that drafts the intent and stops.
