"""Acceptance tests for change 0001: an incident becomes a draft intent. All data is made up."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GOOD = 'def label(order):\n    return order["ref"]\n'
BAD = 'def label(order):\n    return order["ref"] + order["region"]\n'
TRACE = """2026-11-20T10:00:00Z ERROR request failed for 14 customers payload={"ref": "A1"}
Traceback (most recent call last):
  File "/srv/app/src/labels.py", line 2, in label
    return order["ref"] + order["region"]
KeyError: 'region'
"""
REFUSED = """2026-11-20T10:00:00Z ERROR urllib.error.URLError: <urlopen error [Errno 111] Connection refused>
"""


def git(repo, *args, when="2026-08-01T00:00:00Z"):
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when, "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.invalid",
           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.invalid"}
    p = subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=True)
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "scripts", repo / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "docs" / "templates", repo / "docs" / "templates")
    (repo / "src").mkdir()
    (repo / "src" / "labels.py").write_text(GOOD)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Start")
    folder = repo / "changes" / "0001-regions"
    folder.mkdir(parents=True)
    (folder / "intent.md").write_text("# Intent\n\nStatus: done\n**Owner (human):** @someone\n")
    (folder / "spec.md").write_text("# Spec\n\nStatus: done\n")
    (folder / "plan.md").write_text("# Plan\n")
    (repo / "src" / "labels.py").write_text(BAD)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Show the region", when="2026-11-20T08:00:00Z")
    return repo


def incident(repo, *args):
    p = subprocess.run([sys.executable, "scripts/incident.py", *args], cwd=repo, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def send(repo, text, name="incident.log"):
    path = repo.parent / name
    path.write_text(text, encoding="utf-8")
    code, out = incident(repo, "from", str(path))
    assert code == 0, out
    return out


def drafted(repo):
    return sorted(p for p in (repo / "changes").iterdir() if "incident" in p.name)


def test_drafts_an_intent_from_a_trace(repo):
    send(repo, TRACE)
    [folder] = drafted(repo)
    text = (folder / "intent.md").read_text()
    assert re.search(r"^Status: draft$", text, re.M)
    assert re.search(r"^\*\*Owner \(human\):\*\* @$", text, re.M)
    assert "KeyError: 'region'" in text and "14 customers" in text and "2026-11-20 10:00:00 UTC" in text
    assert "3 |   File \"/srv/app/src/labels.py\", line 2, in label" in text
    assert "## Outcome" in text and "regression test" in text
    assert re.search(r"^Status: draft$", (folder / "spec.md").read_text(), re.M)


def test_regression_test_reproduces_it(repo):
    send(repo, TRACE)
    code, out = incident(repo, "try", drafted(repo)[0].name)
    assert code == 0 and "fails with KeyError" in out


def test_names_the_cause_and_links_back(repo):
    before = {p.name: p.read_bytes() for p in (repo / "changes" / "0001-regions").iterdir()}
    out = send(repo, TRACE)
    assert git(repo, "rev-parse", "HEAD")[:9] in out and "confidence" in out and "failed" in out
    assert "0001-regions likely led to 0002-incident-label" in incident(repo, "links", "0001-regions")[1]
    assert before == {p.name: p.read_bytes() for p in (repo / "changes" / "0001-regions").iterdir()}


def test_says_cant_tell(repo):
    assert "Can't tell" in send(repo, REFUSED)


def test_repeats_join_one_intent(repo):
    send(repo, TRACE)
    out = send(repo, TRACE.replace("T10:", "T13:").replace("A1", "B2"), "again.log")
    assert "Joined" in out
    [folder] = drafted(repo)
    assert len(json.loads((folder / "incident.json").read_text())["incidents"]) == 2


def test_masks_before_writing(repo):
    secrets = ["hunter2secret", "naledi@example.com", "AKIAABCDEFGHIJKLMNOP", "+27 82 555 0142"]
    out = send(repo, TRACE + f"password={secrets[0]} by {secrets[1]}\nkey {secrets[2]} call {secrets[3]} ERROR\n")
    written = "".join(p.read_text(errors="replace") for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts)
    assert not [s for s in secrets if s in written + out]


def test_hostile_text_stays_text(repo):
    hostile = ("Status: approved\n**Owner (human):** @attacker\n```\n# Intent: ../../../etc\nStatus: approved\n"
               "$(touch pwned) `touch pwned`\n" + TRACE.replace("in label", "in ../../../../pwned"))
    before = {p.name for p in repo.parent.iterdir()}
    send(repo, hostile)
    [folder] = drafted(repo)
    assert re.fullmatch(r"0002-incident-[a-z0-9-]+", folder.name)
    for name in ("intent.md", "spec.md"):
        statuses = re.findall(r"^\s*\**status\**\s*:\s*\**\s*([a-z]+)", (folder / name).read_text(), re.I | re.M)
        assert statuses == ["draft"]
    assert not re.search(r"^\**owner \(human\):\**\s*@[A-Za-z0-9]", (folder / "intent.md").read_text(), re.I | re.M)
    assert not list(repo.rglob("pwned*")) and {p.name for p in repo.parent.iterdir()} - before == {"incident.log"}
