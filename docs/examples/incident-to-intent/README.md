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
`python tests/sdlc/incident_samples.py score` from this repo. That takes two to four minutes.

## How often it is right

| Made-up incidents | Right | Wrong | Can't tell |
|---|---|---|---|
| 12 used while building it | 12 | 0 | 0 |
| 10 harder ones, first run, rules frozen before they were written | 3 | 2 | 5 |
| The same 10, today's rules | 6 | 0 | 4 |
| 10 with harmless edits near the failure, rules as they were | 3 | 5 | 2 |
| The same 10, first run of the new rules | 5 | 4 | 1 |
| The same 10, after fixing those four, today's rules | 9 | 0 | 1 |
| 8 more, written after today's rules and scored once | 4 | 1 | 3 |

Trust the last row. The rules were adjusted to the others. On those 8, naming the last merge got
2 right and 6 wrong. When the script names a commit, it is still sometimes the wrong one. Its one
wrong answer there said "medium". One author wrote both the incidents and the rules, so real
incidents will be harder still.

## How much the masking misses

| Made-up lines | Leak before | Leak now | Ordinary lines masked by mistake |
|---|---|---|---|
| 60 with secrets and 80 without, written before the masking was changed | 49 | 1 | 5 before, 0 now |
| 20 and 20 more, written after it, first count | 11 | 8 | 0 before, 1 then |
| The same 20 and 20, after fixing what they showed | 11 | 2 | 0 now |

Trust the middle row: a shape that nobody thought of gets through more than a third of the time.
That is why the draft starts by telling you to read it before you share it, and names the lines
it was not sure about. `python tests/sdlc/leak_samples.py --show --all` prints them.

## What is real and what is made up

- Real: the script, the git history search, the masking, and the tests. The Python stack traces
  come from running broken sample code.
- Made up: the shop, its history, the people, the orders and every incident. The web framework
  line in each trace is a stand-in.
- No model is called anywhere. The cause comes from fixed rules in `POINTS`.

## What doesn't work yet

- A harmless edit is skipped only when it leaves alone the part that failed, as the `^` marks in a
  Python 3.11 trace or a JavaScript message show it. Without those, the whole line counts. An edit
  to a line that feeds the failing one is still blamed when it is harmless, with "medium" confidence.
- It can't follow a cause into another language, a config value, or a slow page with no error.
- Only Python gets a regression test, and only for plain functions whose input is in the log. It
  drafted one for 5 of the first 12 incidents and 1 of the 10 harder ones.
- Traces in Python and JavaScript are tested. Other languages go through a general pattern that
  nobody has tried on real traces.
- Masking knows common shapes. A name in the middle of a sentence gets through. So does a password
  with no word such as "password" near it: "just type Winter-Lamp42". Such a line usually sets off
  the warning at the top of the draft, but not always.
- A word such as `user_31` right after "token" or "password" is masked although it is no secret.
- If the incident has no time, or a time with no zone, it names a commit only when that commit wrote
  the failing line or is clearly old enough. Otherwise it says "can't tell" and why.
- JSON on one line of over 2,000 characters is quoted with one field to a line, so its line numbers
  are not those of the file. A string in it over 8,000 characters loses its middle.
- Two tests in `tests/sdlc/test_template.py` fail while any change folder besides 0000 is on the
  branch. See the open questions in `changes/0001-incident-to-intent/spec.md`.
- The page has not been looked at in a browser. None was installed where it was built.

## Best next steps

1. Run it on ten real past incidents whose cause is known. That decides whether to keep it.
2. Use the drafted test to check the cause: run it before and after each suspect commit, and name
   the commit where it starts to fail. That would settle some of the "can't tell" answers.
3. Let `gate.py check` print the links, so a reviewer sees that a change once led to an incident.

## Suggested later (existing files, not changed here)

- `docs/sdlc.md`: a short "When production breaks" step after review.
- `.claude/commands/`: a `/from-incident` command that drafts the intent and stops.
