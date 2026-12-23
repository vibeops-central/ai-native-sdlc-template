# Results on made-up incidents

Each incident was seeded in a throwaway repo, so the true cause is known. "Right" means that
`incident.py` named that commit, or said "can't tell" when no commit was to blame. The repos and
the scorer are in `tests/sdlc/incident_samples.py`. No model was involved.

Two simple rules are scored beside it. "Blame alone" names whoever last touched the failing line.
"Last merge" names the last commit to reach main. Neither one can say that the cause is outside
the repo.

## Eight incidents, written after today's rules

This is the score to trust. The rules were finished first, and nothing was changed after this run.

| Incident | Named cause | Confidence | Regression test | Blame alone | Last merge |
|---|---|---|---|---|---|
| A default was taken away in another file | can't tell (cause is not in the leads) | can't tell | none | wrong | wrong |
| Rounding was changed near a failure that came from new data | right (no cause in the repo, said can't tell) | can't tell | reproduces | wrong | wrong |
| A function moved to another file | right | medium | none | can't tell | right |
| Two inputs changed places | can't tell (cause is not in the leads) | can't tell | none | wrong | right |
| The page got nothing, just after someone edited that line | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |
| A number in a table became text | can't tell (cause is not in the leads) | can't tell | none | wrong | wrong |
| The provider sent an empty reply, just after we added a header | wrong | medium | none | wrong | wrong |
| A field was renamed on the failing line | right | high | none | right | wrong |

- incident.py: 4 right, 1 wrong, 3 can't tell
- Blame alone: 1 right, 6 wrong, 1 can't tell
- Last merge: 2 right, 6 wrong, 0 can't tell

- The rules before the change, on the same eight: 3 right, 2 wrong (one with high confidence), 3 can't tell

The wrong answer blames a harmless new header for an empty reply from the provider.

## Ten incidents with harmless edits near the failure

Written before the rules were changed. Six have a harmless edit in or near the failing line. In
four the nearest edit really is the cause. The rules as they were:

| Incident | Named cause | Confidence | Regression test | Blame alone | Last merge |
|---|---|---|---|---|---|
| A log line was added above the failing line | can't tell (cause is in the leads) | can't tell | reproduces, and passes before the cause | wrong | wrong |
| Only the words on the failing line were changed | wrong | high | reproduces, and passes before the cause | wrong | wrong |
| A variable on the failing line was renamed, and new data met an old bug | wrong | high | none | wrong | wrong |
| One number on the failing line was changed, and that broke it | right | medium | none | right | right |
| A new line above turned a number into text | right | medium | none | wrong | right |
| An unused option was added, and a customer sent a currency we never had | wrong | medium | none | wrong | wrong |
| A check was taken out above the failing line | right | medium | none | wrong | right |
| Words were changed on a failing line in JavaScript | wrong | high | none | wrong | wrong |
| A function began to return two things | can't tell (cause is in the leads) | can't tell | none | wrong | right |
| The provider sent a web page, just after we sorted our keys | wrong | medium | none | wrong | wrong |

- incident.py: 3 right, 5 wrong, 2 can't tell
- Blame alone: 1 right, 9 wrong, 0 can't tell
- Last merge: 4 right, 6 wrong, 0 can't tell

Three of the five wrong answers said "high" confidence.

The new rules ask whether an edit touched the part of the line that failed, whether a line above
sets a value that part uses, and whether a name in the error was really added or taken out. Their
first run gave 5 right, 4 wrong, 1 can't tell. After fixing what those four showed, this score is
tuned and no longer a fair test:

| Incident | Named cause | Confidence | Regression test | Blame alone | Last merge |
|---|---|---|---|---|---|
| A log line was added above the failing line | right | medium | reproduces, and passes before the cause | wrong | wrong |
| Only the words on the failing line were changed | right | medium | reproduces, and passes before the cause | wrong | wrong |
| A variable on the failing line was renamed, and new data met an old bug | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |
| One number on the failing line was changed, and that broke it | right | medium | none | right | right |
| A new line above turned a number into text | right | medium | none | wrong | right |
| An unused option was added, and a customer sent a currency we never had | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |
| A check was taken out above the failing line | right | medium | none | wrong | right |
| Words were changed on a failing line in JavaScript | right | medium | none | wrong | wrong |
| A function began to return two things | can't tell (cause is in the leads) | can't tell | none | wrong | right |
| The provider sent a web page, just after we sorted our keys | right (no cause in the repo, said can't tell) | can't tell | none | wrong | wrong |

- incident.py: 9 right, 0 wrong, 1 can't tell
- Blame alone: 1 right, 9 wrong, 0 can't tell
- Last merge: 4 right, 6 wrong, 0 can't tell

## Ten harder incidents, first run

The rules were committed before these ten were written.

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

## The same ten, with today's rules

The first answer above changed from wrong to "can't tell", and the last one from "can't tell" to right.
In all: 6 right, 0 wrong, 4 can't tell.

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
