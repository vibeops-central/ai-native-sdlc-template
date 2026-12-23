"""Acceptance tests for change 0002: an approval an agent can't write for itself.

They use the made-up repo and throwaway keys in docs/examples/proof-of-approval/.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "docs" / "examples" / "proof-of-approval"
sys.path.insert(0, str(EXAMPLE))

from lab import SPEC, TEST, Lab, approval  # noqa: E402


@pytest.fixture
def lab():
    with Lab() as made:
        yield made


def test_status_line_alone_is_not_an_approval(lab):
    assert "Status: approved" in lab.read(SPEC)
    result = lab.verify()
    assert not result["ok"] and result["verdicts"][0]["kind"] == "missing"


def test_signature_by_a_listed_key_passes(lab):
    lab.sign()
    result = lab.verify()
    assert result["ok"] and result["verdicts"][0]["approver"] == "ada"


@pytest.mark.parametrize("path", [SPEC, SPEC.replace("spec", "intent"), TEST])
def test_any_later_edit_makes_it_stale(lab, path):
    lab.sign()
    lab.write(path, lab.read(path) + "\n")
    lab.commit()
    result = lab.verify()
    assert not result["ok"] and result["verdicts"][0]["kind"] == "stale"
    assert path in result["verdicts"][0]["message"]


def test_key_added_in_the_pull_request_does_not_count(lab):
    lab.write(approval.SIGNERS, lab.read(approval.SIGNERS) + lab.agent.signer_line("ada"))
    lab.commit()
    lab.sign(lab.agent)
    result = lab.verify()
    assert not result["ok"] and result["verdicts"][0]["kind"] == "forged"


def test_signature_without_a_touch_does_not_count(lab):
    lab.sign(flags=0)
    assert not lab.verify()["ok"]


def test_request_shows_the_text_and_what_changed(lab):
    first = lab.request()
    assert "raises `ValueError`" in first and "everything is shown in full" in first
    lab.sign()
    lab.edit(SPEC, "raises `ValueError`", "raises `TypeError`")
    lab.commit()
    again = lab.request()
    assert "raises `TypeError`" in again and "Last approved by ada" in again
    assert f"{TEST}: the same as last time" in again


def test_attack_suite_ends_as_written_down():
    p = subprocess.run([sys.executable, str(EXAMPLE / "attacks.py")], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert p.stdout.count("\n") > 24 and "NOT STOPPED" in p.stdout
