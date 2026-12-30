"""Acceptance tests for change 0003: a pull request must show the repo running."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def section(rel, heading):
    """The text under a `## ` heading, up to the next one, with line breaks made into spaces."""
    text = (ROOT / rel).read_text()
    assert f"\n## {heading}\n" in "\n" + text, f"No section '{heading}' in {rel}"
    return re.sub(r"\s+", " ", ("\n" + text).split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0])


def test_rule_says_when():
    rule = section("AGENTS.md", "Run the repo")
    assert "Every repository can be run" in rule
    assert "Before you open or update the PR of any change that is not docs-only" in rule
    assert "clean checkout" in rule


def test_rule_says_what_counts_as_evidence():
    rule = section("AGENTS.md", "Run the repo")
    for item in ("The complete check", "The results", "Proof of each feature", "What did not run"):
        assert f"- **{item}" in rule, item
    for proof in ("a picture of a screen", "the requests and responses of a service and what it stored",
                  "the output of a library or tool"):
        assert proof in rule, proof
    assert "never from the repo's own code or from the run" in rule


def test_rule_needs_no_tool():
    rule = section("AGENTS.md", "Run the repo")
    assert "none is needed" in rule
    assert not re.search(r"https?://|SKILL\.md|\.claude|npx|plugin", rule)


def test_build_step_points_to_the_rule():
    loop = section("AGENTS.md", "The loop")
    assert '"Run the repo"' in loop.split("4. **Build**", 1)[1].split("5. **Review**", 1)[0]


def test_pr_template_asks_for_the_run():
    text = (ROOT / ".github" / "pull_request_template.md").read_text()
    evidence = text.split("## Evidence", 1)[1].split("\n## ", 1)[0]
    for line in ("Complete check", "Results", "Proof of each feature", "Did not run"):
        assert re.search(rf"^- {line}\b.*:$", evidence, re.M), line


def test_review_blocks_a_missing_run():
    block = section("REVIEW.md", "Block the PR if any of these is true")
    assert "- [ ] The PR of a change that is not docs-only does not show the repo running" in block
    assert "the human approver must accept it" in block
    assert "- [ ] **Run:**" in section("REVIEW.md", "Check, and comment if it fails")


def test_new_repo_needs_nothing_more(tmp_path):
    """The rule adds no setup: a new repo passes its gates and starts a change as before."""
    for rel in ("scripts", "docs", ".github", "changes/0000-repo-init", "tests/acceptance/0000-repo-init"):
        shutil.copytree(ROOT / rel, tmp_path / rel, ignore=shutil.ignore_patterns("__pycache__"))
    for rel in ("AGENTS.md", "sdlc.toml"):
        shutil.copy(ROOT / rel, tmp_path / rel)
    for args in (["check"], ["test"], ["new", "export-csv"]):
        p = subprocess.run([sys.executable, "scripts/gate.py", *args], cwd=tmp_path, capture_output=True, text=True)
        assert p.returncode == 0, p.stdout + p.stderr
