"""Acceptance tests for change 0003: every repo says how it is run, and a change shows the run."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
BLANKS = ("Kind", "Run", "Complete check", "Expected")
SERVICE = {"Kind": "service", "Run": "e2e/run.sh", "Complete check": "make check", "Expected": "e2e/expected"}
SETUP_TEST = "test_agents_says_how_to_run_the_repo"


def run(repo, *args):
    p = subprocess.run([sys.executable, *args], cwd=repo, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def approve(folder):
    intent, spec = folder / "intent.md", folder / "spec.md"
    intent.write_text(intent.read_text().replace("Status: draft", "Status: approved", 1)
                      .replace("**Owner (human):** @", "**Owner (human):** @ada", 1))
    spec.write_text(spec.read_text().replace("Status: draft", "Status: approved", 1))


def section(text, heading):
    """The text under a `## ` heading, up to the next one."""
    assert f"\n## {heading}\n" in text, f"No section '{heading}'"
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


@pytest.fixture
def fresh(tmp_path):
    """A copy of the template as a new repo gets it: with only change 0000, still a draft."""
    for rel in ("scripts", "docs", ".claude", ".github"):
        shutil.copytree(ROOT / rel, tmp_path / rel, ignore=shutil.ignore_patterns("__pycache__"))
    for rel in ("changes/0000-repo-init", "tests/acceptance/0000-repo-init"):
        shutil.copytree(ROOT / rel, tmp_path / rel, ignore=shutil.ignore_patterns("__pycache__"))
    for rel in ("AGENTS.md", "sdlc.toml", "pyproject.toml"):
        shutil.copy(ROOT / rel, tmp_path / rel)
    return tmp_path


def fill(repo, answers, rule="- Use type hints in all Python code."):
    """Do the setup in 0000-repo-init. `answers` fills in the blanks; the others stay empty."""
    approve(repo / "changes" / "0000-repo-init")
    codeowners = repo / ".github" / "CODEOWNERS"
    codeowners.write_text("\n".join(
        l[2:] if l.startswith("# /") or l.startswith("# **") else l
        for l in codeowners.read_text().replace("@YOUR-HANDLE", "@ada").splitlines()) + "\n")
    agents = repo / "AGENTS.md"
    text = agents.read_text()
    for blank, value in answers.items():
        text, n = re.subn(rf"^- {blank}: .*$", f"- {blank}: `{value}`", text, flags=re.M)
        assert n == 1, f"AGENTS.md needs exactly one '{blank}' line"
    agents.write_text(text + (f"\n{rule}\n" if rule else ""))


def setup_result(repo):
    """gate.py check has to pass, so that a failure comes from the setup tests."""
    code, out = run(repo, "scripts/gate.py", "check")
    assert code == 0, out
    return run(repo, "scripts/gate.py", "test")


def failed_tests(out):
    return set(re.findall(r"^FAILED \S+::(\w+)", out, re.M))


def test_ships_with_blanks():
    text = section((ROOT / "AGENTS.md").read_text(), "Run the repo")
    for blank in BLANKS:
        assert len(re.findall(rf"^- {blank}: `<[^`]+>`$", text, re.M)) == 1, blank


def test_setup_fails_until_filled(fresh):
    fill(fresh, {})
    code, out = setup_result(fresh)
    assert code != 0 and failed_tests(out) == {SETUP_TEST}, out
    assert "Fill in 'Kind' under 'Run the repo'" in out


@pytest.mark.parametrize("answer", ["none", "None.", "n/a", "todo", "TBD", ""])
def test_none_is_refused(fresh, answer):
    fill(fresh, {**SERVICE, "Run": answer})
    code, out = setup_result(fresh)
    assert code != 0 and failed_tests(out) == {SETUP_TEST}, out
    assert "Fill in 'Run' under 'Run the repo'" in out


@pytest.mark.parametrize("blank", BLANKS)
def test_every_blank_is_needed(fresh, blank):
    fill(fresh, {k: v for k, v in SERVICE.items() if k != blank})
    code, out = setup_result(fresh)
    assert code != 0 and failed_tests(out) == {SETUP_TEST}, out
    assert f"Fill in '{blank}' under 'Run the repo'" in out


@pytest.mark.parametrize("kind, command", [
    ("app with screens", "e2e/start.sh"),
    ("service", "e2e/run.sh"),
    ("library", "e2e/run.sh"),
    ("app with screens, and a service", "e2e/start.sh, then e2e/run.sh"),
])
def test_each_kind_passes(fresh, kind, command):
    fill(fresh, {**SERVICE, "Kind": kind, "Run": command})
    code, out = setup_result(fresh)
    assert code == 0, out


def test_section_is_not_a_project_rule(fresh):
    fill(fresh, SERVICE, rule=None)
    code, out = setup_result(fresh)
    assert code != 0 and failed_tests(out) == {"test_agents_has_project_rules"}, out


def test_new_spec_has_section(fresh):
    code, out = run(fresh, "scripts/gate.py", "new", "export-csv")
    assert code == 0, out
    text = (fresh / "changes" / "0001-export-csv" / "spec.md").read_text()
    assert "How it is worked out from the input data" in section(text, "What a run shows")
    assert text.index("## What a run shows") < text.index("## Acceptance tests")


def test_template_itself_runs(fresh):
    """The template's own run: a new repo, set up, with the greet example built and used."""
    fill(fresh, SERVICE)
    shutil.copytree(fresh / "docs" / "examples" / "greet", fresh, dirs_exist_ok=True)
    approve(fresh / "changes" / "0001-greet")
    greet = fresh / "src" / "example" / "greet.py"
    greet.parent.mkdir(parents=True)
    (greet.parent / "__init__.py").write_text("")
    greet.write_text('def greet(name: str) -> str:\n    name = name.strip()\n    if not name:\n'
                     '        raise ValueError("name is empty")\n    return f"Hello, {name}!"\n')
    code, out = setup_result(fresh)
    assert code == 0, out
    use = "import sys; sys.path.insert(0, 'src'); from example.greet import greet; print(greet('Ada'))"
    assert run(fresh, "-c", use) == (0, "Hello, Ada!\n")


def test_pr_template_asks_for_run():
    text = section((ROOT / ".github" / "pull_request_template.md").read_text(), "Evidence")
    for line in ("Complete check", "Run with", "Results", "Proof", "Did not run"):
        assert re.search(rf"^- {line}\b.*:$", text, re.M), line


def test_review_blocks_missing_run():
    text = (ROOT / "REVIEW.md").read_text()
    assert "does not show the repo running" in section(text, "Block the PR if any of these is true")
    assert "- [ ] **Run:**" in section(text, "Check, and comment if it fails")


def test_agents_has_the_steps():
    text = (ROOT / "AGENTS.md").read_text()
    build = section(text, "The loop").split("4. **Build**", 1)[1].split("5. **Review**", 1)[0]
    assert '"Run the repo"' in build
    rule = section(text, "Run the repo")
    for kind in ("App with screens", "Service", "Library or command-line tool"):
        assert re.search(rf"^\| {kind} \|", rule, re.M), kind
    assert re.findall(r"^(\d)\. ", rule, re.M) == ["1", "2", "3", "4", "5"]
