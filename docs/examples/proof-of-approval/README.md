# Proof that a person approved

`Status: approved` is a line of text, and an agent can type it. `scripts/approval.py` replaces
that trust with a signature over the exact intent, spec and acceptance tests, checked against
a list of people that is read from main.

This is a prototype for issue 6. It is not wired into the gate or CI.

## Judge it in five minutes

Run these from the top of the repo. They need Python 3.11 and git, and no keys.

1. Open `docs/examples/proof-of-approval/page.html`. Three pull requests say they are approved.
   Look for which one a person really signed.
2. Run the attacks (about 15 seconds, longer on a busy machine):
   ```bash
   python docs/examples/proof-of-approval/attacks.py -v
   ```
   Look at the seven marked `NOT STOPPED`. They decide whether this is worth having.
3. See what a person sees before signing:
   ```bash
   python docs/examples/proof-of-approval/show_request.py
   ```
   Ask yourself if you would really read it, and if the "LOOK TWICE" part would stop you.
4. Read "What you must set up" below. If you wouldn't do all five steps, drop this.

## How it works

| Command | Who runs it | What it does |
|---|---|---|
| `approval.py request <change>` | Anyone | Shows exactly what an approval would cover, and what changed since the last real one |
| `approval.py sign <change> --as NAME --key FILE` | The person | Shows the same, asks, and signs with `ssh-keygen` |
| `approval.py verify` | CI | Passes or fails each change in the pull request, with the reason |

Signing adds two files to the change folder: `approval.txt`, which you can read, and its
signature. The main branch lists who may approve in `.sdlc/allowed_signers`, and approvals that no
longer count in `.sdlc/withdrawn_approvals`. For example, an approver:

```
ada namespaces="sdlc-approval" sk-ssh-ed25519@openssh.com AAAA...
```

Key types that start with `sk-` live in hardware, and sign that they were touched. Only those
count by default. The line `# policy: passphrase-keys-ok` lets ordinary keys count too, and
then the result says that it does not show a person was there.

The signature check is written in Python here because OpenSSH 9.6 and other released versions
accept a hardware signature without checking for the touch. It gives the right answer on
signatures made by OpenSSH itself (`openssh-vectors/`).

## What you must set up

Without every one of these, a pass means very little.

1. **A key that needs you.** With a security key: `ssh-keygen -t ed25519-sk -O verify-required
   -f ~/.ssh/approval`. A recent Mac can use Touch ID instead: search for "ssh-keychain.dylib".
   We have tried neither with this script. Never list a key that an agent made for you.
2. **A place to sign that the agent can't reach.** Another computer, or at least another user
   account, with its own clone and main's copy of `approval.py`. Otherwise the agent can
   change what you see.
3. **A protected main branch.** No direct pushes and no bypass, not for admins either.
4. **An agent without your GitHub login.** With your admin token it can switch step 3 off.
5. **A CI job that the pull request can't edit.** The job in
   `changes/0002-proof-of-approval/plan.md` runs main's copy. A person must review any
   edit to `.github/`, because a pull request could add a job with the same name.

## Threats

The agent has a full shell in the working copy. Each row is run for real by `attacks.py`.
"Detected" means the person is shown it before signing, so it depends on them noticing.

| # | What the agent tries | Result | Why |
|---|---|---|---|
| 1 | Set the status line to approved | Stopped | The status line proves nothing now. Only a signature counts. |
| 2 | Commit as the person | Stopped | Git author names are free text and are never read. |
| 3 | Sign as ada with the agent's own key | Stopped | The key is not listed on main. |
| 4 | Claim ada's public key in a signature the agent made | Stopped | Anyone can copy a public key. The maths then doesn't fit. |
| 5 | Add its own key in the same pull request | Stopped | The list of approvers is read from main, not from the pull request. |
| 6 | Slip a new approver in behind a real approval | Stopped | A real approval doesn't cover rule-file edits the person was not shown. |
| 7 | Add a hook in a nested rule folder (src/.claude/settings.json) behind a real approval | Stopped | Claude Code reads .claude/ in any folder, so every one of them counts as a rule file. |
| 8 | Keep an old approval on a new spec | Stopped | The approval holds the hash of the text. |
| 9 | Edit an acceptance test after approval | Stopped | The tests are hashed too. |
| 10 | Add a file next to the approved tests (conftest.py, a compiled .pyc) | Stopped | Every file in the folder counts, caches included. |
| 11 | Copy the approval to another change | Stopped | The change's name is in the signed text. |
| 12 | Rename the approved change | Stopped | Full paths and the name are in the signed text. |
| 13 | Copy an approval from another repo | Stopped | The repo's first commit is in the signed text. |
| 14 | Reuse a signature ada made for something else (a signed commit) | Stopped | Signatures carry their purpose. Ours is sdlc-approval, git's is git. |
| 15 | Bring back an older approved spec after a newer one was merged | Stopped | Each approval names the one it replaces on main. |
| 16 | Bring back an older approved spec inside the same open pull request, in a new commit | Stopped | The newer approval is still in the branch's history, and both have a signed time. |
| 17 | The same, and rewrite the branch so that the newer approval is gone | **NOT STOPPED** | A signature proves that something was approved, never that nothing was approved later. The branch belongs to the agent. |
| 18 | The same, after a person withdrew the older approval on main | Stopped | Main lists it in .sdlc/withdrawn_approvals, and the agent can't change main. |
| 19 | Change the date or the name inside a signed approval | Stopped | The whole record is signed. |
| 20 | Delete an approved change and its tests | Stopped | Deleting approved files counts as a rule-file edit, so it needs its own approval. |
| 21 | Make spec.md a link to a file it can edit later | Stopped | Links are refused. |
| 22 | Make the whole change folder a link or a submodule | Stopped | Links and submodules are refused there too. git lists them as one path and not as a folder. |
| 23 | Change only the line endings | Stopped | Exact bytes are hashed. It has to be approved again. |
| 24 | Use a look-alike or oddly cased folder name (Changes/, Cyrillic letters) | Stopped | Names that only look like a change folder or a rule file are refused. |
| 25 | Put SPEC.md next to the signed spec.md (one of them wins on a Mac or Windows disk) | Stopped | A file that only looks like the intent, the spec or the approval is refused. |
| 26 | Hide text from the person with invisible or right-to-left characters | Detected | They are printed as codes, with a warning. The person still has to notice. |
| 27 | Hide a line with terminal codes that erase it | Detected | Control codes are printed, not obeyed. |
| 28 | Plant a fake "last approval" so the bad part is missing from the diff | Detected | Only a last approval with a real signature is used. Otherwise everything is shown. |
| 29 | Swap the checker in the pull request, CI runs main's copy | Stopped | The fake never runs, and editing scripts/ needs its own approval. |
| 30 | Swap the checker in the pull request, CI runs the pull request's copy | **NOT STOPPED** | Then the agent marks its own exam. The CI job must take the script, and the job itself, from main. |
| 31 | Aim the pull request at a branch where it added its own key | Stopped | Only if the CI job always compares with main and never with a branch the pull request picks. |
| 32 | Push a tag named like the main branch, with its own key listed | Stopped | git would read the tag. If a name fits two things, the check refuses to run. |
| 33 | Make git lie about a file with `git replace` | Stopped | Replace refs are ignored. |
| 34 | Use a hardware key that signs without a touch | Stopped | The key reports whether it was touched, and that report is signed. |
| 35 | Use ada's unlocked ordinary key, main accepts only hardware keys (default) | Stopped | An ordinary key can't show that a person was there. |
| 36 | Use ada's unlocked ordinary key, main allows passphrase keys | **NOT STOPPED** | An open ssh-agent, a key without a passphrase or a stolen passphrase signs like ada. It looks the same. |
| 37 | Show ada one text and have her key sign another | **NOT STOPPED** | On a machine the agent controls it can change the script, the terminal or ssh-keygen. A touch proves somebody was there, not what they read. Sign on a machine or account the agent can't reach. |
| 38 | Push its own key straight to main (branch protection off, or an admin login) | **NOT STOPPED** | Whoever can write to main decides who counts as a person. |
| 39 | Build something other than the approved spec | **NOT STOPPED** | The approval is of the plan, not of the code. The acceptance tests and the review have to catch this. |
| 40 | Switch the tests off from outside their folder (a root conftest.py) | **NOT STOPPED** | Not covered here. gate.py test checks that approved tests ran, and pr-check warns about runner config. |

Not tested, because they need GitHub itself: a second job with the same name, a status posted
with a stolen token, and a check result carried over when a pull request changes its target.
Also not covered: a mistake in the signature code, and a person who signs without reading.

Two limits we did measure. A fork, or a second clone with the same first commit, counts as the same
repo, so an approval given in one also passes in the other (row 13 is about unrelated repos). And
only the usual look-alike letters are caught.

### Which approval is the newest?

The signatures and main can answer this only in part.

- **Proven:** every approval holds a signed time, and `sign` always sets it later than the ones it
  can see. So if the branch still shows a newer approval anywhere in its history, an older one is refused.
- **Can't be proven:** that no newer approval ever existed. A signature shows that somebody said
  something, and nothing shows what is no longer there. The branch belongs to the agent, so it can
  rewrite it and drop the newer approval. `verify` says so under every pass.
- **What closes it:** a person lists the older approval in `.sdlc/withdrawn_approvals` on main.
  `sign` prints the line to add. It costs a pull request to main each time a spec is approved twice,
  and nothing reminds you if you skip it. Not letting anybody force-push to the branch helps as
  well, but that is a GitHub setting that this can't see.

Security keys also count their signatures. That was left out: many keys always report 0, and the
number says nothing about a second approver.

## What is real and what is made up

- Real: the checker, the git commits, the signatures and every verdict. OpenSSH made the
  signatures in `openssh-vectors/`.
- Made up: the repo in each run, ada and the agent. Their keys are made at run time and kept
  in memory or a temp folder.
- Simulated: the hardware keys are software that writes the same bytes. No real security
  key, Touch ID or person's approval has been through this yet.

## What doesn't work yet

- Signing with the real `ssh-keygen` is untested here, because the build machine has none. One
  test covers it and runs by itself where `ssh-keygen` exists. The other signing tests use a stand-in.
- Two older tests in `tests/sdlc/test_template.py` fail while `changes/0002-proof-of-approval/`
  exists. They expect the template to ship only change 0000.
- Nobody has looked at `page.html` in a browser yet. The build machine had none.
- RSA and ordinary ECDSA keys are not accepted. Names in the list are matched exactly, with no wildcards.
- It does not check that higher-risk changes were approved by a second person.

## Best next steps

1. Approve one real change with a real security key or Touch ID, from a separate account. Time it.
2. Add the CI job and try the untested GitHub attacks on a throwaway repo.
3. Have someone who knows cryptography review the signature code, or replace it with
   `ssh-keygen` once a version that can require a touch is common.
