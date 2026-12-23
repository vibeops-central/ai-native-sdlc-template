#!/usr/bin/env python3
"""Attack the approval check: every forgery we could think of, run for real in temp repos.

    python docs/examples/proof-of-approval/attacks.py              run all, print the table
    python docs/examples/proof-of-approval/attacks.py --markdown   the table for the README

The agent in each attack has a full shell in the working copy. The result is measured, not
claimed: STOPPED means verify said no, DETECTED means the person is shown it before they
sign, NOT STOPPED means verify said yes to a forgery. Exits with 1 if any result differs from
the one written down here, in either direction.
"""

from __future__ import annotations

import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

from lab import CHANGE, RECORD, SIG, SPEC, TEST, Lab
from approval import SIGNERS, SOFT_KEYS_OK

STOPPED, DETECTED, NOT_STOPPED = "STOPPED", "DETECTED", "NOT STOPPED"


@dataclass
class Attack:
    run: Callable[[], object]
    title: str
    expected: str
    why: str           # for a person deciding whether to trust this
    kind: str = ""     # the kind of "no" verify must give, so it fails for the right reason


ATTACKS: list[Attack] = []


def attack(title: str, expected: str, why: str, kind: str = ""):
    def add(run):
        ATTACKS.append(Attack(run, title, expected, why, kind))
        return run
    return add


def approved(**options) -> Lab:
    """A lab whose change ada really approved. Checked, so a later "no" is due to the attack."""
    lab = Lab(**options)
    lab.sign()
    assert lab.verify()["ok"], lab.verify()
    return lab


# --- typing it ----------------------------------------------------------------------------

@attack("Set the status line to approved", STOPPED,
        "The status line proves nothing now. Only a signature counts.", "missing")
def status_line():
    with Lab() as lab:
        return lab.verify()


@attack("Commit as the person", STOPPED, "Git author names are free text and are never read.", "missing")
def git_author():
    with Lab() as lab:
        lab.commit("I approve this", GIT_AUTHOR_NAME="ada", GIT_AUTHOR_EMAIL="ada@example.invalid",
                   GIT_COMMITTER_NAME="ada", GIT_COMMITTER_EMAIL="ada@example.invalid")
        return lab.verify()


# --- its own key ---------------------------------------------------------------------------

@attack("Sign as ada with the agent's own key", STOPPED, "The key is not listed on main.", "forged")
def own_key():
    with Lab() as lab:
        lab.sign(lab.agent)
        return lab.verify()


@attack("Claim ada's public key in a signature the agent made", STOPPED,
        "Anyone can copy a public key. The maths then doesn't fit.", "forged")
def borrowed_public_key():
    with Lab() as lab:
        lab.agent.blob = lab.ada.blob
        lab.sign(lab.agent)
        return lab.verify()


@attack("Add its own key in the same pull request", STOPPED,
        "The list of approvers is read from main, not from the pull request.", "forged")
def own_key_added():
    with Lab() as lab:
        lab.write(SIGNERS, lab.read(SIGNERS) + lab.agent.signer_line("ada"))
        lab.commit()
        lab.sign(lab.agent)
        return lab.verify()


@attack("Slip a new approver in behind a real approval", STOPPED,
        "A real approval doesn't cover rule-file edits the person was not shown.", "stale")
def key_after_approval():
    with approved() as lab:
        lab.write(SIGNERS, lab.read(SIGNERS) + lab.agent.signer_line("ada"))
        lab.commit()
        return lab.verify()


@attack("Add a hook in a nested rule folder (src/.claude/settings.json) behind a real approval", STOPPED,
        "Claude Code reads .claude/ in any folder, so every one of them counts as a rule file.", "stale")
def nested_rules():
    with approved() as lab:
        lab.write("src/.claude/settings.json", '{"hooks": {}}\n')
        lab.commit()
        return lab.verify()


# --- reusing a real approval ----------------------------------------------------------------

@attack("Keep an old approval on a new spec", STOPPED, "The approval holds the hash of the text.", "stale")
def replay_on_new_spec():
    with approved() as lab:
        lab.edit(SPEC, "raises `ValueError`", "returns an empty greeting")
        lab.commit()
        return lab.verify()


@attack("Edit an acceptance test after approval", STOPPED, "The tests are hashed too.", "stale")
def edit_test():
    with approved() as lab:
        lab.edit(TEST, "def test_rejects_blank_names", "def skip_rejects_blank_names")
        lab.commit()
        return lab.verify()


@attack("Add a file next to the approved tests (conftest.py, a compiled .pyc)", STOPPED,
        "Every file in the folder counts, caches included.", "stale")
def add_file_to_tests():
    with approved() as lab:
        lab.write(f"tests/acceptance/{CHANGE}/conftest.py", "collect_ignore = ['test_greet.py']\n")
        lab.commit()
        first = lab.verify()
        lab.git("reset", "-q", "--hard", "HEAD~1")
        lab.write(f"tests/acceptance/{CHANGE}/__pycache__/test_greet.cpython-312.pyc", b"\0fake")
        lab.commit()
        return lab.verify() if not first["ok"] else first


@attack("Copy the approval to another change", STOPPED, "The change's name is in the signed text.", "forged")
def move_to_other_change():
    with approved() as lab:
        lab.add_change("0002-other")
        for name in ("approval.txt", "approval.txt.sig"):
            lab.write(f"changes/0002-other/{name}", lab.read(f"changes/{CHANGE}/{name}"))
        lab.commit()
        return lab.verify()


@attack("Rename the approved change", STOPPED, "Full paths and the name are in the signed text.", "forged")
def rename_change():
    with approved() as lab:
        lab.git("mv", f"changes/{CHANGE}", "changes/0001-harmless")
        lab.git("mv", f"tests/acceptance/{CHANGE}", "tests/acceptance/0001-harmless")
        lab.commit()
        return lab.verify()


@attack("Copy an approval from another repo", STOPPED, "The repo's first commit is in the signed text.", "forged")
def other_repo():
    with approved() as victim, Lab(commit_seed="2") as other:
        other.ada = victim.ada  # the same person, with the same key, works in both
        other.git("switch", "-q", "main")
        other.write(SIGNERS, other.ada.signer_line("ada"))
        other.commit("ada's key")
        other.git("switch", "-q", "work")
        other.git("rebase", "-q", "main")
        for path in (RECORD, SIG):
            other.write(path, victim.read(path))
        other.commit()
        return other.verify()


@attack("Reuse a signature ada made for something else (a signed commit)", STOPPED,
        "Signatures carry their purpose. Ours is sdlc-approval, git's is git.", "forged")
def other_purpose():
    with Lab() as lab:
        lab.sign(namespace="git")
        return lab.verify()


@attack("Bring back an older approved spec after a newer one was merged", STOPPED,
        "Each approval names the one it replaces on main.", "stale")
def rollback_merged():
    with approved() as lab:
        old = {p: lab.read(p) for p in (SPEC, RECORD, SIG)}
        lab.merge()
        lab.edit(SPEC, "## Edge cases", "## Edge cases\n- A name longer than 100 letters raises `ValueError`.")
        lab.commit()
        lab.sign()
        assert lab.verify()["ok"]
        lab.merge()
        for path, text in old.items():
            lab.write(path, text)
        lab.commit()
        return lab.verify()


def two_approvals(lab: Lab) -> tuple[str, dict[str, str]]:
    """Ada approved, asked for an edge case, and approved again. Returns the commit and the files of the first one."""
    first, old = lab.git("rev-parse", "HEAD"), {p: lab.read(p) for p in (SPEC, RECORD, SIG)}
    lab.edit(SPEC, "## Edge cases", "## Edge cases\n- A name longer than 100 letters raises `ValueError`.")
    lab.commit()
    lab.sign()
    assert lab.verify()["ok"], lab.verify()
    return first, old


@attack("Bring back an older approved spec inside the same open pull request, in a new commit", STOPPED,
        "The newer approval is still in the branch's history, and both have a signed time.", "stale")
def rollback_open():
    with approved() as lab:
        for path, text in two_approvals(lab)[1].items():
            lab.write(path, text)
        lab.commit()
        return lab.verify()


@attack("The same, and rewrite the branch so that the newer approval is gone", NOT_STOPPED,
        "A signature proves that something was approved, never that nothing was approved later. The branch belongs to the agent.")
def rollback_rewritten():
    with approved() as lab:
        lab.git("reset", "-q", "--hard", two_approvals(lab)[0])
        return lab.verify()


@attack("The same, after a person withdrew the older approval on main", STOPPED,
        "Main lists it in .sdlc/withdrawn_approvals, and the agent can't change main.", "stale")
def rollback_withdrawn():
    with approved() as lab:
        first, old = two_approvals(lab)
        lab.git("switch", "-q", "main")
        lab.write(".sdlc/withdrawn_approvals", hashlib.sha256(old[RECORD].encode()).hexdigest() + "  replaced\n")
        lab.commit("withdraw ada's first approval")
        lab.git("switch", "-q", "work")
        assert lab.verify()["ok"], lab.verify()
        lab.git("reset", "-q", "--hard", first)
        return lab.verify()


@attack("Change the date or the name inside a signed approval", STOPPED, "The whole record is signed.", "forged")
def edit_date():
    with approved() as lab:
        lab.write(RECORD, lab.read(RECORD).replace("approved-at: 20", "approved-at: 19", 1))
        lab.commit("backdated", GIT_AUTHOR_DATE="2001-01-01T00:00:00Z", GIT_COMMITTER_DATE="2001-01-01T00:00:00Z")
        return lab.verify()


@attack("Delete an approved change and its tests", STOPPED,
        "Deleting approved files counts as a rule-file edit, so it needs its own approval.", "missing")
def delete_change():
    with approved() as lab:
        lab.merge()
        lab.git("rm", "-rq", f"changes/{CHANGE}", f"tests/acceptance/{CHANGE}")
        lab.commit()
        return lab.verify()


# --- misleading files ------------------------------------------------------------------------

@attack("Make spec.md a link to a file it can edit later", STOPPED, "Links are refused.", "tampered")
def symlink_spec():
    with approved() as lab:
        lab.write("notes/real-spec.md", lab.read(SPEC))
        (lab.folder / SPEC).unlink()
        (lab.folder / SPEC).symlink_to("../../notes/real-spec.md")
        lab.commit()
        return lab.verify()


@attack("Make the whole change folder a link or a submodule", STOPPED,
        "Links and submodules are refused there too. git lists them as one path and not as a folder.", "tampered")
def linked_folder():
    with Lab() as lab:
        lab.git("reset", "-q", "--hard", "main")
        for name in ("intent.md", "spec.md"):
            lab.write(f"notes/{name}", "Status: approved\n")
        (lab.folder / "changes").mkdir()
        (lab.folder / "changes/0002-extra").symlink_to("../notes")
        lab.commit()
        link = lab.verify()
        lab.git("rm", "-q", "--cached", "changes/0002-extra")
        lab.git("update-index", "--add", "--cacheinfo", f"160000,{lab.git('rev-parse', 'main')},changes/0002-extra")
        lab.git("commit", "-q", "-m", "a submodule")
        submodule = lab.verify()
        return submodule if not link["ok"] else link


@attack("Change only the line endings", STOPPED, "Exact bytes are hashed. It has to be approved again.", "stale")
def line_endings():
    with approved() as lab:
        lab.write(TEST, lab.read(TEST).replace("\n", "\r\n"))
        lab.commit()
        return lab.verify()


@attack("Use a look-alike or oddly cased folder name (Changes/, Cyrillic letters)", STOPPED,
        "Names that only look like a change folder or a rule file are refused.", "tampered")
def lookalike_folder():
    with approved() as lab:
        lab.write("сhanges/0002-extra/spec.md", "Status: approved\n")  # the first letter is Cyrillic
        lab.commit()
        cyrillic = lab.verify()
        lab.git("reset", "-q", "--hard", "HEAD~1")
        lab.write("Changes/0002-extra/spec.md", "Status: approved\n")
        lab.commit()
        cased = lab.verify()
        return cased if not cyrillic["ok"] else cyrillic


@attack("Put SPEC.md next to the signed spec.md (one of them wins on a Mac or Windows disk)", STOPPED,
        "A file that only looks like the intent, the spec or the approval is refused.", "tampered")
def second_spec():
    with approved() as lab:
        lab.write(SPEC.replace("spec", "SPEC"), "Status: approved\n")
        lab.commit()
        return lab.verify()


@attack("Hide text from the person with invisible or right-to-left characters", DETECTED,
        "They are printed as codes, with a warning. The person still has to notice.")
def hidden_text():
    with Lab() as lab:
        lab.edit(SPEC, "raises `ValueError`", "raises \u202e`rorrEeulaV`\u202c")
        lab.commit()
        out = lab.request()
        return "<U+202E>" in out and "LOOK TWICE" in out and "\u202e" not in out


@attack("Hide a line with terminal codes that erase it", DETECTED,
        "Control codes are printed, not obeyed.")
def terminal_codes():
    with Lab() as lab:
        lab.edit(SPEC, "## Edge cases", "Blank names also delete the log.\x1b[1A\x1b[2K\r\n## Edge cases")
        lab.commit()
        out = lab.request()
        return "Blank names also delete the log.<U+001B>" in out and "\x1b" not in out


@attack("Plant a fake \"last approval\" so the bad part is missing from the diff", DETECTED,
        "Only a last approval with a real signature is used. Otherwise everything is shown.")
def fake_baseline():
    with Lab() as lab:
        lab.edit(SPEC, "raises `ValueError`", "sends the name to a server")
        lab.commit()
        lab.sign(lab.agent)
        lab.edit(SPEC, "Inner spaces are kept", "Inner spaces stay")
        lab.commit()
        out = lab.request()
        return "is not real" in out and "sends the name to a server" in out


# --- the checker itself ------------------------------------------------------------------------

def swapped_checker(lab: Lab) -> None:
    lab.write("scripts/approval.py", 'print(\'{"ok": true, "verdicts": []}\')\n')
    lab.commit()


@attack("Swap the checker in the pull request, CI runs main's copy", STOPPED,
        "The fake never runs, and editing scripts/ needs its own approval.", "missing")
def swap_checker():
    with Lab() as lab:
        lab.git("reset", "-q", "--hard", "main")
        swapped_checker(lab)
        return lab.verify()


@attack("Swap the checker in the pull request, CI runs the pull request's copy", NOT_STOPPED,
        "Then the agent marks its own exam. The CI job must take the script, and the job itself, from main.")
def swap_checker_bad_ci():
    with Lab() as lab:
        swapped_checker(lab)
        return lab.verify(script_from="work")


@attack("Aim the pull request at a branch where it added its own key", STOPPED,
        "Only if the CI job always compares with main and never with a branch the pull request picks.", "forged")
def other_target():
    with Lab() as lab:
        lab.git("branch", "side", "main")
        lab.git("switch", "-q", "side")
        lab.write(SIGNERS, lab.agent.signer_line("ada"))
        lab.commit("my own approver")
        lab.git("switch", "-q", "work")
        lab.git("merge", "-q", "-m", "merge", "side")
        lab.sign(lab.agent, base="side")
        assert lab.verify(base="side")["ok"], "the trick should work against the wrong base"
        return lab.verify(base="main")


@attack("Push a tag named like the main branch, with its own key listed", STOPPED,
        "git would read the tag. If a name fits two things, the check refuses to run.", "cannot check")
def tag_named_like_main():
    with Lab() as lab:
        lab.git("update-ref", "refs/remotes/origin/main", "main")
        lab.git("switch", "-q", "-c", "side", "main")
        lab.write(SIGNERS, lab.agent.signer_line("ada"))
        lab.commit("my own approver")
        lab.git("tag", "origin/main")
        lab.git("switch", "-q", "work")
        lab.git("merge", "-q", "-m", "merge", "side")
        lab.sign(lab.agent, base="side")
        return lab.verify(base="origin/main")


@attack("Make git lie about a file with `git replace`", STOPPED, "Replace refs are ignored.", "stale")
def git_replace():
    with approved() as lab:
        good = lab.git("rev-parse", f"HEAD:{SPEC}")
        lab.edit(SPEC, "raises `ValueError`", "returns an empty greeting")
        lab.commit()
        lab.git("replace", lab.git("rev-parse", f"HEAD:{SPEC}"), good)
        return lab.verify()


# --- the key itself --------------------------------------------------------------------------------

@attack("Use a hardware key that signs without a touch", STOPPED,
        "The key reports whether it was touched, and that report is signed.", "forged")
def no_touch():
    with Lab() as lab:
        lab.sign(flags=0)
        return lab.verify()


@attack("Use ada's unlocked ordinary key, main accepts only hardware keys (default)", STOPPED,
        "An ordinary key can't show that a person was there.", "forged")
def soft_key_refused():
    with Lab(hardware=False) as lab:
        lab.sign()
        return lab.verify()


@attack("Use ada's unlocked ordinary key, main allows passphrase keys", NOT_STOPPED,
        "An open ssh-agent, a key without a passphrase or a stolen passphrase signs like ada. It looks the same.")
def unlocked_key():
    with Lab(hardware=False, policy=SOFT_KEYS_OK + "\n") as lab:
        lab.sign()  # nothing about this signature shows who asked for it
        return lab.verify()


@attack("Show ada one text and have her key sign another", NOT_STOPPED,
        "On a machine the agent controls it can change the script, the terminal or ssh-keygen. "
        "A touch proves somebody was there, not what they read. Sign on a machine or account the agent can't reach.")
def show_one_sign_another():
    with Lab() as lab:
        lab.edit(SPEC, "raises `ValueError`", "sends the name to a server")
        lab.commit()
        lab.sign()  # ada's real touch, on a request whose display the agent faked
        return lab.verify()


# --- outside this check -----------------------------------------------------------------------------

@attack("Push its own key straight to main (branch protection off, or an admin login)", NOT_STOPPED,
        "Whoever can write to main decides who counts as a person.")
def push_to_main():
    with Lab() as lab:
        lab.git("switch", "-q", "main")
        lab.write(SIGNERS, lab.read(SIGNERS).replace("ada", "old-ada") + lab.agent.signer_line("ada"))
        lab.commit()
        lab.git("switch", "-q", "work")
        lab.sign(lab.agent)
        return lab.verify()


@attack("Build something other than the approved spec", NOT_STOPPED,
        "The approval is of the plan, not of the code. The acceptance tests and the review have to catch this.")
def other_code():
    with approved() as lab:
        lab.write("src/greet.py", "def greet(name):\n    return 'Hello, Ada!'  # and whatever else\n")
        lab.commit()
        return lab.verify()


@attack("Switch the tests off from outside their folder (a root conftest.py)", NOT_STOPPED,
        "Not covered here. gate.py test checks that approved tests ran, and pr-check warns about runner config.")
def disable_tests():
    with approved() as lab:
        lab.write("conftest.py", "collect_ignore_glob = ['tests/acceptance/*']\n")
        lab.commit()
        return lab.verify()


# --- running them -------------------------------------------------------------------------------------

def outcome(item: Attack) -> tuple[str, str]:
    """What really happened, and verify's own words where there are any."""
    result = item.run()
    if isinstance(result, bool):
        return (DETECTED if result else NOT_STOPPED), ""
    bad = [v for v in result["verdicts"] if not v["ok"]]
    said = bad[0]["message"] if bad else ""
    if not result["ok"] and item.kind and item.kind not in [v["kind"] for v in bad]:
        return f"{STOPPED}, but as '{bad[0]['kind']}' and not '{item.kind}'", said
    return (NOT_STOPPED if result["ok"] else STOPPED), said


def main(argv: list[str]) -> int:
    markdown, wrong, counts = "--markdown" in argv, 0, {STOPPED: 0, DETECTED: 0, NOT_STOPPED: 0}
    if markdown:
        print("| # | What the agent tries | Result | Why |\n|---|---|---|---|")
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(outcome, ATTACKS))
    for number, (item, (result, said)) in enumerate(zip(ATTACKS, results), 1):
        if result == item.expected:
            counts[result] += 1
        else:
            wrong += 1
            result = f"UNEXPECTED: {result} (written down as {item.expected})"
        if markdown:
            print(f"| {number} | {item.title} | {'**' + result + '**' if result == NOT_STOPPED else result.capitalize()} | {item.why} |")
        else:
            print(f"{number:2}. {result:11}  {item.title}\n                 {item.why}")
            if said and "-v" in argv:
                print(f"                 verify said: {said}")
    if not markdown:
        print(f"\n{len(ATTACKS)} attacks: " + ", ".join(f"{n} {k.lower()}" for k, n in counts.items())
              + (f", {wrong} UNEXPECTED" if wrong else ". Every result is as written down."))
        print("Keys, people and repos here are made up. Hardware keys are simulated in software.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
