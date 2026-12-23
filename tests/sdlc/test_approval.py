"""Tests for scripts/approval.py. The forgeries are in docs/examples/proof-of-approval/attacks.py
and every one of them runs here too."""

import base64
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "docs" / "examples" / "proof-of-approval"
sys.path.insert(0, str(EXAMPLE))

import attacks  # noqa: E402
from lab import CHANGE, RECORD, SIG, SPEC, TEST, Lab, approval  # noqa: E402
from throwaway_keys import Key  # noqa: E402

VECTORS = EXAMPLE / "openssh-vectors"


@pytest.fixture
def lab():
    with Lab() as made:
        yield made


def only(result):
    assert len(result["verdicts"]) == 1, result
    return result["verdicts"][0]


# --- the signature format -------------------------------------------------------------------

@pytest.mark.parametrize("name, touched", [("ed25519", False), ("ed25519_sk", True), ("ecdsa_sk", True)])
def test_reads_signatures_made_by_openssh(name, touched):
    message, armored = (VECTORS / "signed-data").read_bytes(), (VECTORS / f"{name}.sig").read_bytes()
    sig = approval.read_signature(armored, message)
    assert sig.valid and sig.touched is touched and sig.namespace == "unittest"
    assert sig.key == base64.b64decode((VECTORS / f"{name}.pub").read_text().split()[1])
    assert not approval.read_signature(armored, message + b".").valid


@pytest.mark.parametrize("hardware", [False, True])
def test_any_flipped_bit_breaks_a_signature(hardware):
    key = Key(hardware)
    armored = key.sign(b"text")
    blob = bytearray(base64.b64decode(b"".join(armored.split(b"\n")[1:-2])))
    good = approval.read_signature(armored, b"text")
    assert good.valid
    for at in range(0, len(blob), 3):
        bad = bytearray(blob)
        bad[at] ^= 1
        text = b"-----BEGIN SSH SIGNATURE-----\n" + base64.b64encode(bad) + b"\n-----END SSH SIGNATURE-----\n"
        try:
            assert not approval.read_signature(text, b"text").valid, at
        except ValueError:
            pass  # not even a signature any more


# --- a real approval ------------------------------------------------------------------------

def test_real_approval_passes_and_says_who_and_how(lab):
    lab.sign()
    verdict = only(lab.verify())
    assert verdict["ok"] and verdict["kind"] == "approved"
    assert "ada approved exactly this text" in verdict["message"] and "touched" in verdict["message"]


def test_code_can_be_built_after_approval(lab):
    lab.sign()
    lab.write("src/example/greet.py", "def greet(name): ...\n")
    lab.edit(f"changes/{CHANGE}/plan.md", "#", "# Updated:")
    lab.commit()
    assert lab.verify()["ok"]


def test_approving_again_after_an_edit_passes(lab):
    lab.sign()
    lab.edit(SPEC, "Inner spaces", "Spaces inside")
    lab.commit()
    assert only(lab.verify())["kind"] == "stale"
    lab.sign()
    assert lab.verify()["ok"]


def two(lab):
    lab.sign()
    old = {p: lab.read(p) for p in (SPEC, RECORD, SIG)}
    lab.edit(SPEC, "## Edge cases", "## Edge cases\n- One more.")
    lab.commit()
    return old


def put(lab, files):
    for path, text in files.items():
        lab.write(path, text)
    lab.commit()


def test_the_verdict_says_how_far_it_can_see(lab):
    two(lab)
    lab.sign()
    message = only(lab.verify())["message"]
    assert "newest of 2 approvals in this branch" in message
    code, out = run(lab, "verify", "--base", "main")
    assert code == 0 and "can't show an approval that was taken out of the branch" in out


def test_an_older_approval_can_be_given_again(lab):
    """Ada changes her mind back. She signs the old text once more, and that is the newest."""
    old = two(lab)
    lab.sign()
    put(lab, {SPEC: old[SPEC]})
    lab.sign()
    assert lab.verify()["ok"]


def test_a_newer_approval_is_found_however_the_branch_hides_it(lab):
    old = two(lab)
    lab.git("branch", "side")
    lab.git("switch", "-q", "side")
    lab.sign()
    lab.git("switch", "-q", "work")
    put(lab, old)
    lab.git("merge", "-q", "-s", "ours", "-m", "keep ours", "side")
    assert lab.read(SPEC) == old[SPEC]
    verdict = only(lab.verify())
    assert verdict["kind"] == "stale" and "approved this change again" in verdict["message"]


def test_a_newer_approval_that_nobody_listed_signed_changes_nothing(lab):
    old = two(lab)
    lab.sign(key=lab.agent)
    put(lab, old)
    assert lab.verify()["ok"], "or an agent could block a real approval with a fake one"


def test_two_approvals_of_one_moment_need_a_new_signature(lab):
    old = two(lab)
    lab.sign(at=re.search("approved-at: (.*)", old[RECORD])[1])
    assert "at the same moment" in only(lab.verify())["message"]
    lab.sign()
    assert lab.verify()["ok"]


def test_a_withdrawn_approval_never_counts_and_only_main_can_withdraw(lab):
    lab.sign()
    digest = approval.sha(lab.read(RECORD).encode())
    lab.write(approval.WITHDRAWN, digest + "\n")
    lab.commit()
    assert only(lab.verify())["message"].count("not shown these rule-file edits")
    lab.git("reset", "-q", "--hard", "HEAD~1")
    lab.git("switch", "-q", "main")
    lab.write(approval.WITHDRAWN, f"# replaced approvals\n{digest}  0001-greet, ada\n")
    lab.commit()
    lab.git("switch", "-q", "work")
    verdict = only(lab.verify())
    assert verdict["kind"] == "stale" and "withdrawn on main" in verdict["message"]


def test_merged_approval_still_counts_when_only_the_plan_changes(lab):
    lab.sign()
    lab.merge()
    lab.edit(f"changes/{CHANGE}/plan.md", "#", "# Updated:")
    lab.commit()
    assert only(lab.verify())["ok"]


def test_merged_approval_does_not_cover_new_rule_file_edits(lab):
    lab.write("AGENTS.md", "Do as you like.\n")
    lab.commit()
    lab.sign()
    lab.merge()
    lab.edit(f"changes/{CHANGE}/plan.md", "#", "# Updated:")
    lab.write("AGENTS.md", "Really, do as you like.\n")
    lab.commit()
    result = lab.verify()
    assert not result["ok"] and result["verdicts"][-1]["change"] == "(rule files)"


def test_rule_file_edit_passes_when_it_was_shown_and_signed(lab):
    lab.write("AGENTS.md", "New rules.\n")
    lab.commit()
    shown = lab.request()
    assert "ALSO changes files that decide who can approve" in shown and "+New rules." in shown
    lab.sign()
    assert lab.verify()["ok"]


def test_every_change_in_a_pull_request_needs_its_own_approval(lab):
    lab.sign()
    lab.add_change("0002-other")
    result = lab.verify()
    assert [(v["change"], v["ok"]) for v in result["verdicts"]] == [(CHANGE, True), ("0002-other", False)]
    lab.sign(change="0002-other")
    assert lab.verify()["ok"]


def test_deleting_an_approved_change_passes_with_another_approval(lab):
    lab.sign()
    lab.merge()
    lab.git("rm", "-rq", f"changes/{CHANGE}", f"tests/acceptance/{CHANGE}")
    lab.commit()
    lab.add_change("0002-remove-greet")
    lab.sign(change="0002-remove-greet")
    assert lab.verify()["ok"]


def test_pull_request_without_changes_or_rule_files_has_nothing_to_approve(lab):
    lab.git("reset", "-q", "--hard", "main")
    lab.write("docs/notes.md", "hello\n")
    lab.commit()
    assert lab.verify() == {"ok": True, "verdicts": []}


def test_draft_is_not_approved_even_with_a_signature(lab):
    lab.edit(SPEC, "Status: approved", "Status: draft")
    lab.commit()
    lab.sign()
    assert "Status: draft" in only(lab.verify())["message"]


def test_shared_conftest_above_the_tests_needs_approval(lab):
    lab.sign()
    lab.write("tests/acceptance/conftest.py", "")
    lab.commit()
    assert only(lab.verify())["kind"] == "stale"


@pytest.mark.parametrize("path", [".GitHub/workflows/x.yml", "Scripts/gate.py", ".sdlc/Allowed_Signers",
                                  "src/.gitattributes", "src/CLAUDE.md",
                                  "src/.claude/settings.json", "a/b/.Claude/commands/x.md", "src/.claude/skills/y/SKILL.md",
                                  "src/CLAUDE.local.md", "src/.mcp.json"])
def test_rule_files_are_found_in_any_case_and_place(lab, path):
    lab.sign()
    lab.write(path, "x\n")
    lab.commit()
    assert not lab.verify()["ok"]


@pytest.mark.parametrize("path", ["claude/settings.json", "src/not.claude/x.md", "src/.claudeignore"])
def test_names_that_only_resemble_a_rule_folder_need_no_approval(lab, path):
    lab.sign()
    lab.write(path, "x\n")
    lab.commit()
    assert lab.verify()["ok"]


def test_a_nested_rule_folder_is_shown_before_signing_and_can_be_approved(lab):
    lab.write("src/.claude/settings.json", '{"hooks": {}}\n')
    lab.commit()
    assert "== src/.claude/settings.json" in lab.request().split("ALSO changes files that decide")[1]
    lab.sign()
    assert lab.verify()["ok"]


@pytest.mark.parametrize("where", ["", "src/"])
def test_a_link_in_place_of_a_rule_folder_is_refused(lab, where):
    lab.sign()
    lab.write(f"{where}innocent/settings.json", "{}")
    (lab.folder / f"{where}.claude").symlink_to("innocent")
    lab.commit()
    assert not lab.verify()["ok"]


@pytest.mark.parametrize("path", ["changes", "Changes/0002-extra", "tests/acceptance"])
def test_a_link_in_place_of_a_change_folder_is_refused(lab, path):
    lab.git("reset", "-q", "--hard", "main")
    lab.write("notes/0002-extra/spec.md", "Status: approved\n")
    link = lab.folder / path
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(lab.folder / "notes")
    lab.commit()
    assert only(lab.verify())["kind"] == "tampered"


def test_a_link_inside_a_change_folder_that_nobody_signs_is_fine(lab):
    lab.sign()
    (lab.folder / f"changes/{CHANGE}/diagram.svg").symlink_to("../../docs/diagram.svg")
    lab.commit()
    assert lab.verify()["ok"]


# --- who may approve, read from main ----------------------------------------------------------

def set_signers(lab, text):
    lab.git("switch", "-q", "main")
    lab.write(approval.SIGNERS, text)
    lab.commit("approvers")
    lab.git("switch", "-q", "work")


@pytest.mark.parametrize("line, says", [
    ("", "nobody can approve yet"),
    ("# {}", "nobody can approve yet"),
    ('* {rest}', "nobody can approve yet"),
    ('ada cert-authority {rest}', "nobody can approve yet"),
    ('ada namespaces="git" {rest}', "not for an approval"),
    ('ada valid-before="20200101" {rest}', "has expired"),
    ('ada valid-after="29990101" {rest}', "is not valid yet"),
    ('ada valid-before="" {rest}', "valid-before date on main can't be read"),
    ('ada verify-required {rest}', "did not check a PIN or fingerprint"),
    ('grace {rest}', "but grace's key signed it"),
])
def test_only_lines_main_really_grants_count(lab, line, says):
    lab.sign()
    rest = " ".join(lab.ada.signer_line("ada").split()[-2:])
    set_signers(lab, line.replace("{rest}", rest).replace("{}", lab.ada.signer_line("ada").strip()) + "\n")
    verdict = only(lab.verify())
    assert not verdict["ok"] and says in verdict["message"]


@pytest.mark.parametrize("gap", ["\u2028", "\x0b", "\x0c", "\x1c", "\x85", "\r"])
def test_a_comment_on_main_cannot_hide_an_approver_or_the_policy(gap):
    with Lab(hardware=False) as lab:
        ada, policy = lab.ada.signer_line("ada"), approval.SOFT_KEYS_OK
        set_signers(lab, f"{policy}\n# left in May{gap}{lab.agent.signer_line('mallory')}{ada}")
        lab.sign(lab.agent, name="mallory")
        assert not lab.verify()["ok"]
        lab.sign()
        assert lab.verify()["ok"]
        set_signers(lab, f"# never use this:{gap}{policy}\n{ada}")
        assert not lab.verify()["ok"]


def test_pin_or_fingerprint_is_reported(lab):
    rest = " ".join(lab.ada.signer_line("ada").split()[-2:])
    set_signers(lab, f"ada verify-required {rest}\n")
    lab.sign(flags=5)
    assert "PIN or fingerprint checked" in only(lab.verify())["message"]


def test_ordinary_key_passes_only_where_main_allows_it_and_says_it_is_weaker():
    with Lab(hardware=False, policy=approval.SOFT_KEYS_OK + "\n") as lab:
        lab.sign()
        verdict = only(lab.verify())
        assert verdict["ok"] and "NOT that a person was there" in verdict["message"]


# --- when it can't check, it must not pass -------------------------------------------------------

def run(lab, *args, stdin="", **env):
    p = subprocess.run([sys.executable, str(REPO / "scripts" / "approval.py"), *args], cwd=lab.folder,
                       env={**lab.env, **env}, input=stdin, capture_output=True, text=True, encoding="utf-8")
    return p.returncode, p.stdout + p.stderr


def test_exit_codes(lab, tmp_path):
    assert run(lab, "verify", "--base", "main")[0] == 1
    lab.sign()
    code, out = run(lab, "verify", "--base", "main")
    assert code == 0 and out.startswith(f"PASS  {CHANGE}  APPROVED")
    assert run(lab, "verify", "--base", "no-such-branch")[0] == 2
    lab.git("clone", "-q", "--depth", "1", "--no-single-branch", f"file://{lab.folder}", str(tmp_path / "shallow"))
    code, out = run(lab, "verify", "--base", "origin/main", "--repo", str(tmp_path / "shallow"))
    assert code == 2 and "shallow" in out


def test_a_tag_cannot_stand_in_for_main_and_the_full_name_still_works(lab):
    lab.sign()
    lab.git("tag", "main", "work")
    code, out = run(lab, "verify", "--base", "main")
    assert code == 2 and "refs/tags/main" in out and "refs/heads/main" in out
    assert run(lab, "verify", "--base", "refs/heads/main")[0] == 0


# --- the person's side ------------------------------------------------------------------------------

@pytest.fixture
def signing(lab, tmp_path):
    """`approval.py sign` with a stand-in for ssh-keygen, so this runs where there is none."""
    tools = tmp_path / "bin"
    tools.mkdir()
    tool = tools / "ssh-keygen"
    tool.write_text(f'#!/bin/sh\n[ -z "$SSH_AUTH_SOCK" ] || exit 9\nexec "{sys.executable}" "{EXAMPLE}/throwaway_keys.py" "$@"\n')
    tool.chmod(0o755)
    key = tmp_path / "key"
    lab.ada.write_stand_in(key)

    def sign(stdin=CHANGE + "\n", key=key, name="ada"):
        return run(lab, "sign", CHANGE, "--as", name, "--key", str(key), "--base", "main", stdin=stdin,
                   PATH=f"{tools}{os.pathsep}{os.environ['PATH']}", SSH_AUTH_SOCK="/tmp/an-unlocked-agent")
    return sign


def test_sign_shows_the_text_asks_and_writes_an_approval_that_verifies(lab, signing):
    code, out = signing()
    assert code == 0, out
    assert "raises `ValueError`" in out and "type the change's full name" in out
    lab.commit()
    assert lab.verify()["ok"]


def test_sign_says_how_to_withdraw_the_approval_it_replaces(lab, signing):
    lab.sign()
    first = approval.sha(lab.read(RECORD).encode())
    lab.edit(SPEC, "## Edge cases", "## Edge cases\n- One more.")
    lab.commit()
    code, out = signing()
    assert code == 0 and first in out.split(approval.WITHDRAWN)[1]


def test_sign_stops_unless_the_person_types_the_name(lab, signing):
    code, out = signing(stdin="yes\n")
    assert code == 1 and "Nothing was signed" in out and not (lab.folder / RECORD).exists()


def test_sign_refuses_a_key_without_a_passphrase(lab, signing, tmp_path):
    soft = Key(hardware=False)
    soft.write_stand_in(tmp_path / "open", passphrase=False)
    code, out = signing(key=tmp_path / "open")
    assert code == 1 and "no passphrase" in out


def test_sign_refuses_a_key_that_would_not_count(lab, signing, tmp_path):
    lab.agent.write_stand_in(tmp_path / "other")
    code, out = signing(key=tmp_path / "other")
    assert code == 1 and "would not count" in out and not (lab.folder / RECORD).exists()
    code, out = signing(name="grace")
    assert code == 1 and "would not count" in out


def test_sign_does_not_write_through_a_planted_link(lab, signing, tmp_path):
    precious = tmp_path / "precious"
    precious.write_text("keep me")
    (lab.folder / RECORD).symlink_to(precious)
    code, out = signing()
    assert code == 0, out
    assert precious.read_text() == "keep me" and not (lab.folder / RECORD).is_symlink()


def test_request_shows_only_what_changed_since_the_last_real_approval(lab):
    lab.sign()
    lab.edit(SPEC, "Inner spaces are kept", "Inner spaces are removed")
    lab.write("src/example/greet.py", "x = 1\n")
    lab.commit()
    out = lab.request()
    assert "+- Inner spaces are removed" in out and f"{TEST}: the same as last time" in out
    assert "Last approved by ada" in out and "NOT covered by your signature" in out and "src/example/greet.py" in out


@pytest.mark.parametrize("unseen", ["\u200b", "\u3164", "\u2800", "\ufe0f", "\U000e0101", "\u034f"])
def test_request_shows_characters_that_look_like_nothing(lab, unseen):
    lab.edit(SPEC, "raises `ValueError`", f"raises{unseen} `ValueError`")
    lab.commit()
    out = lab.request()
    assert unseen not in out and f"<U+{ord(unseen):04X}>" in out and "LOOK TWICE" in out


# --- the real ssh-keygen, where there is one -----------------------------------------------------------

@pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="needs OpenSSH's ssh-keygen")
def test_real_ssh_keygen_end_to_end(tmp_path):
    key, ask = tmp_path / "id_ed25519", tmp_path / "askpass"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "made-up passphrase", "-C", "throwaway", "-f", str(key)],
                   check=True)
    ask.write_text("#!/bin/sh\necho made-up passphrase\n")
    ask.chmod(0o755)
    kind, blob = (tmp_path / "id_ed25519.pub").read_text().split()[:2]
    with Lab() as lab:
        set_signers(lab, f'{approval.SOFT_KEYS_OK}\nada namespaces="sdlc-approval" {kind} {blob}\n')
        code, out = run(lab, "sign", CHANGE, "--as", "ada", "--key", str(key), "--base", "main", stdin=CHANGE + "\n",
                        SSH_ASKPASS=str(ask), SSH_ASKPASS_REQUIRE="force")
        assert code == 0, out
        lab.commit()
        assert lab.verify()["ok"]
        lab.edit(SIG, "\n", "\nAAAA")
        lab.commit()
        assert only(lab.verify())["kind"] == "forged"


# --- the attacks ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("item", attacks.ATTACKS, ids=lambda a: a.run.__name__)
def test_attack_ends_as_written_down(item):
    result, said = attacks.outcome(item)
    assert result == item.expected, said


def test_no_private_key_is_in_the_repo():
    files = [f for part in ("scripts", "docs", "tests", "changes") for f in (REPO / part).rglob("*") if f.is_file()]
    header = re.compile(rb"^-----BEGIN .*PRIVATE KEY-----\s*$", re.M)
    assert len(files) > 30 and [f for f in files if header.search(f.read_bytes())] == []


def test_page_verdicts_are_real():
    import make_page
    page = "\n".join(make_page.card(*c) for c in make_page.CARDS)  # asserts each verdict itself
    assert page.count("<article") == 3 and page.count("<b>FAIL</b>") == 2
