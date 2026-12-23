# Results on made-up incidents

Each incident was seeded in a throwaway repo, so the true cause is known. "Right" means that
`incident.py` named that commit, or said "can't tell" when no commit was to blame. The repos and
the scorer are in `tests/sdlc/incident_samples.py`. No model was involved.

Two simple rules are scored beside it. "Blame alone" names whoever last touched the failing line.
"Last merge" names the last commit to reach main. Neither one can say that the cause is outside
the repo.

## Ten harder incidents, first run

This is the score to trust. The rules were committed before these ten were written.

| Incident | Named cause | Confidence | Regression test | Blame alone | Last merge |
|---|---|---|---|---|---|
| A later commit really changed the failing line, but harmlessly | wrong | high | reproduces, and passes before the cause | wrong | wrong |
| An old bug met new data, no recent change to blame | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |
| Someone reverted a fix | right | high | none | right | right |
| A slow page, with no error or route in the alert | can't tell (cause is not in the leads) | can't tell | none | can't tell | right |
| The API changed shape, the page crashed | can't tell (cause is not in the leads) | can't tell | none | wrong | right |
| A config number became text | can't tell (cause is not in the leads) | can't tell | none | wrong | right |
| A library update removed a function | can't tell (cause is not in the leads) | can't tell | none | wrong | right |
| A class changed, with no merge and no change folder | right | high | none | wrong | right |
| A certificate expired, just after someone edited that line | wrong | high | none | wrong | wrong |
| Filed days after it began, with a newer edit nearby | can't tell (cause is in the leads) | can't tell | none | right | wrong |

- incident.py: 3 right, 2 wrong, 5 can't tell
- Blame alone: 2 right, 7 wrong, 1 can't tell
- Last merge: 6 right, 4 wrong, 0 can't tell

Both wrong answers said "high" confidence.

## The same ten, after three fixes

These fixes came from the mistakes above, so this score is no longer a fair test.

- Editing the line that noticed a network, disk or certificate failure no longer counts.
- "High" now needs two kinds of proof: the place it failed, and a name from the error.
- `requirements.txt` counts as code.

| Incident | Named cause | Confidence | Regression test | Blame alone | Last merge |
|---|---|---|---|---|---|
| A later commit really changed the failing line, but harmlessly | wrong | medium | reproduces, and passes before the cause | wrong | wrong |
| An old bug met new data, no recent change to blame | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |
| Someone reverted a fix | right | high | none | right | right |
| A slow page, with no error or route in the alert | can't tell (cause is not in the leads) | can't tell | none | can't tell | right |
| The API changed shape, the page crashed | can't tell (cause is not in the leads) | can't tell | none | wrong | right |
| A config number became text | can't tell (cause is not in the leads) | can't tell | none | wrong | right |
| A library update removed a function | right | medium | none | wrong | right |
| A class changed, with no merge and no change folder | right | medium | none | wrong | right |
| A certificate expired, just after someone edited that line | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |
| Filed days after it began, with a newer edit nearby | can't tell (cause is in the leads) | can't tell | none | right | wrong |

- incident.py: 5 right, 1 wrong, 4 can't tell
- Blame alone: 2 right, 7 wrong, 1 can't tell
- Last merge: 6 right, 4 wrong, 0 can't tell

## The twelve used while building

The rules and these twelve grew together, so expect a high score. The brief asked for two with a
cause outside the repo, and one where the obvious commit is wrong. This set has two of the first
and two of the second ("only reformatted it" and "two commits in one merge").

| Incident | Named cause | Confidence | Regression test | Blame alone | Last merge |
|---|---|---|---|---|---|
| The failing line was changed two hours earlier | right | high | reproduces, and passes before the cause | right | right |
| A field was dropped in another file | right | medium | reproduces, and passes before the cause | wrong | wrong |
| The last commit on the failing line only reformatted it | right | medium | reproduces, and passes before the cause | wrong | wrong |
| Written 20 days ago, merged 90 minutes before | right | medium | reproduces, and passes before the cause | wrong | right |
| A JavaScript stack trace | right | high | none | right | right |
| An alert with no stack trace | right | medium | none | can't tell | right |
| An exported issue with personal details | right | high | none | wrong | right |
| The payment provider refused connections | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |
| The disk filled up, just after someone edited that file | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |
| A config key was renamed, no stack trace | right | medium | none | can't tell | right |
| A database column was renamed | right | medium | none | wrong | right |
| Two commits in one merge, one of them guilty | right | high | reproduces, and passes before the cause | wrong | wrong |

- incident.py: 12 right, 0 wrong, 0 can't tell
- Blame alone: 2 right, 8 wrong, 2 can't tell
- Last merge: 7 right, 5 wrong, 0 can't tell
