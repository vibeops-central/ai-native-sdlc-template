# Intent: 0002-proof-of-approval

Status: draft
<!-- draft -> approved: a human approves the intent and the spec together. -->
<!-- An agent drafted this from issue 6. Nobody has confirmed it yet. -->
**Owner (human):** @
**Date:**

## Problem
The gate checks that a status line says `approved`. It does not check who wrote it. Agents
commit under the person's name, so an agent can approve its own spec and nothing notices
(issue 6, "Prove that a human approved, not the agent").

## Outcome
- An approval is a signature over the exact intent, spec and acceptance tests, by a key that
  is listed on the protected main branch.
- Editing any of those files afterwards makes the approval stale.
- The person sees what they are approving, in plain words, before they sign.
- CI can tell a real approval from a missing, stale or forged one, and says why.
- There is an honest, runnable list of what an agent can still get past.

## Out of scope
- Wiring it into the gate, the workflow, the hook or CODEOWNERS. The plan suggests how.
- Proving that the code matches the spec.
- Checking that higher-risk changes were approved by a second person.

## Constraints
- git and the Python standard library only. Signing uses `ssh-keygen`.
- No private key in the repo, not even a test key.
