# Spec: 0002-proof-of-approval

Status: draft
Risk: higher
<!-- draft -> approved (a human sets this here AND in intent.md; if sdlc.toml turns the lock on, they also run `python scripts/gate.py lock 0002-proof-of-approval`) -> done -->
<!-- Risk: higher, because this decides what counts as a human approval. -->

## Behaviour
1. `.sdlc/allowed_signers` on main lists who may approve, one key per line, in the format
   `ssh-keygen` uses. Only that copy counts, never the pull request's.
2. `approval.py request <change>` prints every file the approval covers. Files that are the
   same as at the last real approval are named, and changed ones are shown as a diff. It also shows
   edits to rule files, and names the changed files that the approval does not cover.
3. `approval.py sign <change> --as NAME --key FILE` shows the same, asks the person to type the
   change's name, then signs with `ssh-keygen`. It writes `approval.txt` and
   `approval.txt.sig` in the change folder.
4. The signed text holds the repo's first commit, the change, the approver, the time, the
   approval on main that it replaces, a sha256 for each covered file, and one for each rule
   file the pull request edits.
5. `approval.py verify` checks everything a pull request touches and gives one line per change:
   approved, missing, stale, forged or tampered, with the reason. Exit code 0 is a pass, 1 a fail, and 2 means
   it could not check. CI must treat 1 and 2 as failures.
6. By default only hardware keys count, and only if the key reports a touch. Main can also
   allow ordinary keys with `# policy: passphrase-keys-ok`. The result then says that it does
   not show a person was there.
7. An approval is refused when the pull request's own history shows a newer real one for the same
   change, by the signed times, or when main lists it in `.sdlc/withdrawn_approvals`. Every pass says
   that a newer approval removed by rewriting the branch can't be seen.
8. `.claude/` counts as rule files in any folder, and so do `CLAUDE.local.md` and `.mcp.json`.
9. It reads git commits only. It never runs or trusts anything from the pull request.

## Edge cases
- The code changes after approval: still approved. Only the intent, spec and tests are covered.
- Any other byte in a covered file changes, line endings included: stale.
- A file is added to the acceptance folder, caches included: stale.
- A covered file or a whole change folder is a link, or a name only looks like a change folder, a
  rule file, the intent, the spec or the approval: tampered.
- The name given for main fits a branch and also a tag: exit code 2.
- An old approval comes back after a newer one was merged: stale.
- An old approval comes back in an open pull request: stale if the newer one is anywhere in the
  branch's history or main withdrew the old one. Otherwise it passes.
- Two real approvals of one change have the same signed second: stale, sign again.
- A line in `.sdlc/withdrawn_approvals` on main can't be read: exit code 2.
- An approved change is deleted: needs another change whose approval lists the deletion.
- A shallow clone, an unknown branch or more than one merge base: exit code 2.
- No usable line in `.sdlc/allowed_signers` on main: fails, and says that nobody can approve yet.

## Acceptance tests
Each one maps to a test in `tests/acceptance/0002-proof-of-approval/`.

| # | Given / when / then | Test |
|---|---|---|
| 1 | Given only `Status: approved`, verify fails as missing | `test_status_line_alone_is_not_an_approval` |
| 2 | Given a signature by a key listed on main, verify passes and names the person | `test_signature_by_a_listed_key_passes` |
| 3 | Given an approval, when the intent, spec or a test changes, verify fails as stale and names the file | `test_any_later_edit_makes_it_stale` |
| 4 | Given a key added in the same pull request, its signature fails as forged | `test_key_added_in_the_pull_request_does_not_count` |
| 5 | Given a hardware key that was not touched, verify fails | `test_signature_without_a_touch_does_not_count` |
| 6 | Request shows the full text the first time and only the changes after a real approval | `test_request_shows_the_text_and_what_changed` |
| 7 | The attack suite ends as written down, including the attacks that get through | `test_attack_suite_ends_as_written_down` |

## Open questions
- **Hardware keys only?** Proposal: yes. An ordinary key can't show that a person was there,
  and that is the point of issue 6. The cost is that every approver needs a security key or a
  Mac with Touch ID.
- **Who sets the status line?** It has to say approved before signing, so the signature covers
  it. Proposal: the person still sets it, as AGENTS.md says. Alone it proves nothing now.
- **From approved to done.** Editing the status line to `done` makes the approval stale.
  Proposal: keep that, and stop using `done`, or sign once more.
- **Second human for higher risk.** `request` reminds the person, but verify does not compare
  the signer with the owner. In a repo with one person that rule can't be met.
- **Withdrawing approvals.** Should every second approval need a line on main? It is the only thing
  that stops an older one from coming back after the branch is rewritten, and it costs a pull request.
- **The acceptance tests use `docs/examples/proof-of-approval/lab.py`**, which their own
  approval would not cover. Move it into the acceptance folder if this change goes ahead?
- **The template ships its `changes/` folder.** `tests/sdlc/test_template.py` expects only
  `0000-repo-init` there, so two of its tests fail while this folder exists.
