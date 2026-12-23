# Plan: 0002-proof-of-approval

Keep this true. If the work drifts from the plan, update it in the same commit.

This is a prototype, built before approval so that there is something to judge. The spec is
still a draft, so `gate.py pr-check` fails on this branch, as it should.

## Steps
1. Read and check OpenSSH signatures with the standard library, tested against signatures
   that OpenSSH made.
2. `verify`, reading commits only, with who may approve taken from main.
3. `request` and `sign`.
4. The attack suite, with every result measured and the ones that get through kept in.
5. The page, made from real verify output.

## Files touched
- `scripts/approval.py`
- `tests/sdlc/test_approval.py`
- `tests/acceptance/0002-proof-of-approval/test_proof_of_approval.py`
- `docs/examples/proof-of-approval/`

## Suggested wiring (not done here, each needs a person)
1. **A CI job that a pull request can't edit.** `pull_request_target` takes the job from
   the default branch. It is safe here only because the job never runs the pull request's code. Take the
   exact commit from the event. This job has not been run on GitHub yet.

   ```yaml
   # .github/workflows/approval.yml
   name: Approval
   on:
     pull_request_target:
       branches: [main]
       types: [opened, synchronize, reopened, edited]
   permissions:
     contents: read
   jobs:
     approval:
       runs-on: ubuntu-latest
       env:
         PR: ${{ github.event.pull_request.number }}
         HEAD: ${{ github.event.pull_request.head.sha }}
       steps:
         - uses: actions/checkout@v4
           with: { ref: main, fetch-depth: 0, persist-credentials: false }
         - run: git fetch --no-tags origin "refs/pull/$PR/head"
         - run: python3 -I scripts/approval.py verify --base refs/remotes/origin/main --head "$HEAD"
   ```
   Give the full name of main, as above. The checkout also fetches tags, and git reads a tag called
   `origin/main` before the branch. Always run `verify` without a change name in CI, so that it checks the whole pull request.
2. **Branch protection on main.** Require the `approval` check, with GitHub Actions as its
   only accepted source. Require branches to be up to date. No bypass, for admins too.
3. **CODEOWNERS.** Give `/.sdlc/`, `/.github/` and `/scripts/` an owner, and require that review. A pull
   request can add its own job called `approval`, and only a person looking at `.github/`
   catches that.
4. **`gate.py`.** Add `.sdlc/allowed_signers`, `.sdlc/withdrawn_approvals` and nested `.claude/` folders to the rule files. `pr-check` has the same weakness
   as the old approval: CI runs the pull request's copy of it. Run main's copy.
5. **The hook.** Block `approval.py sign` and `ssh-keygen -Y sign` for the agent. This is a
   courtesy, not a defence.
6. **AGENTS.md.** Say that only a person runs `approval.py sign`.
7. **`tests/sdlc/test_template.py`.** Allow change folders in the template's own repo.

The first pull request that adds `.sdlc/allowed_signers` can't be checked by it. A person
merges that one by hand, after reading the key's fingerprint off their own device.

## Risks
- The signature checks are our own code (about 150 lines). They only read public data, and they are
  tested against OpenSSH's own signatures, but nobody else has reviewed them. If they are wrong, a
  forgery passes.
- People may sign without reading. A signature shows that somebody agreed, not that they thought about it.
- An older approval can come back if the branch is rewritten and nobody withdrew it on main.
- Any edit means signing again. If that gets annoying, people will ask for a way around it.
