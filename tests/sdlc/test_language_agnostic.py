"""Tests for language support (Python and TypeScript), from change 0001-language-agnostic.

They were that change's acceptance tests; they moved here when its folder was removed.

Each test runs the gate in a throwaway copy of the repo. TypeScript runs use a stand-in
`npx` on PATH that writes a Vitest-shaped JSON report, so no Node or network is needed.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SUPPORTED = ("python", "typescript")

GIT_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
}

FAKE_NPX = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
Path(os.environ["FAKE_NPX_LOG"]).write_text(json.dumps(args))
scenario = json.loads(Path(os.environ["FAKE_NPX_SCENARIO"]).read_text())
if scenario.get("no_report"):
    sys.exit(1)
out = next(a.split("=", 1)[1] for a in args if a.startswith("--outputFile="))
Path(out).write_text(json.dumps(scenario["report"]))
sys.exit(scenario.get("exit", 0))
"""


# --- helpers ----------------------------------------------------------------------------

@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for rel in ("scripts", "docs/templates", ".claude"):
        shutil.copytree(REPO / rel, root / rel, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(REPO / "pyproject.toml", root / "pyproject.toml")
    return root


def settings(repo, text):
    (repo / "sdlc.toml").write_text(text)


def run(repo, *args, env=None):
    p = subprocess.run([sys.executable, "scripts/gate.py", *args], cwd=repo,
                       capture_output=True, text=True, env=env or GIT_ENV)
    return p.returncode, p.stdout + p.stderr


def new_change(repo, slug, files):
    assert run(repo, "new", slug)[0] == 0
    name = next(p.name for p in (repo / "changes").iterdir() if p.name.endswith(slug))
    for filename, text in files.items():
        (repo / "tests" / "acceptance" / name / filename).write_text(text)
    return name


def approve(repo, name):
    folder = repo / "changes" / name
    intent, spec = folder / "intent.md", folder / "spec.md"
    intent.write_text(intent.read_text().replace("Status: draft", "Status: approved", 1)
                      .replace("**Owner (human):** @", "**Owner (human):** @owner", 1))
    spec.write_text(spec.read_text().replace("Status: draft", "Status: approved", 1))


def ts_file(repo, name, filename):
    return str((repo / "tests" / "acceptance" / name / filename).resolve())


def report(*files):
    """files: (absolute path, [(title, status), ...]) pairs -> a Vitest JSON report."""
    return {"testResults": [
        {"name": path, "assertionResults": [
            {"title": t, "fullName": t, "status": s} for t, s in results]}
        for path, results in files
    ]}


def fake_npx(tmp_path, scenario):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    npx = bin_dir / "npx"
    npx.write_text(FAKE_NPX)
    npx.chmod(npx.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "scenario.json").write_text(json.dumps(scenario))
    return {
        **GIT_ENV,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "FAKE_NPX_LOG": str(tmp_path / "npx-args.json"),
        "FAKE_NPX_SCENARIO": str(tmp_path / "scenario.json"),
    }


def npx_args(tmp_path):
    return json.loads((tmp_path / "npx-args.json").read_text())


def hook(repo, tool, **tool_input):
    event = json.dumps({"tool_name": tool, "tool_input": tool_input})
    p = subprocess.run([sys.executable, ".claude/hooks/protect_acceptance.py"], cwd=repo,
                       input=event, capture_output=True, text=True,
                       env={"CLAUDE_PROJECT_DIR": str(repo), "PATH": ""})
    return p.returncode, p.stderr


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, env=GIT_ENV)


def commit(repo, message="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def start_git(repo):
    git(repo, "init", "-q", "-b", "main")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "pr")


TS_TEST = "import { test, expect } from 'vitest'\ntest('ok', () => expect(1).toBe(1))\n"
PY_TWO = "def test_one():\n    assert True\n\n\ndef test_two():\n    assert True\n"


# --- 1-4: the language setting ----------------------------------------------------------

def test_default_language_is_python(repo):
    code, out = run(repo, "language")
    assert code == 0 and out.strip() == "python"
    name = new_change(repo, "greet", {"test_greet.py": "def test_ok():\n    assert True\n"})
    approve(repo, name)
    assert run(repo, "check")[0] == 0
    assert run(repo, "test")[0] == 0


def test_language_ignores_case(repo):
    settings(repo, 'acceptance_lock = false\nlanguage = " TypeScript "\n')
    code, out = run(repo, "language")
    assert code == 0 and out.strip() == "typescript"


def test_unsupported_language_fails(repo):
    settings(repo, 'language = "rust"\n')
    for command in (("check",), ("test",), ("pr-check", "main"), ("language",)):
        code, out = run(repo, *command)
        assert code != 0, command
        assert "rust" in out and "not supported" in out, command
        assert all(lang in out for lang in SUPPORTED), command


def test_unreadable_settings_fail(repo):
    settings(repo, "acceptance_lock = = nonsense")
    code, out = run(repo, "check")
    assert code != 0
    assert "Mode:" in out and "sdlc.toml can't be read" in out


# --- 5-10: TypeScript runs --------------------------------------------------------------

def ts_repo_with_change(repo, files=None):
    settings(repo, 'language = "typescript"\n')
    name = new_change(repo, "greet", files or {"greet.test.ts": TS_TEST})
    approve(repo, name)
    return name


def test_typescript_runs_vitest_on_approved_only(repo, tmp_path):
    name = ts_repo_with_change(repo)
    draft = new_change(repo, "later", {"later.test.ts": TS_TEST})
    env = fake_npx(tmp_path, {"report": report(
        (ts_file(repo, name, "greet.test.ts"), [("ok", "passed")]))})
    code, out = run(repo, "test", env=env)
    args = npx_args(tmp_path)
    assert args[:3] == ["--no-install", "vitest", "run"]
    assert "--reporter=json" in args
    assert any(a.startswith("--outputFile=") for a in args)
    assert any(name in a for a in args)
    assert not any(draft in a for a in args)
    assert code == 0, out


def test_typescript_all_passed(repo, tmp_path):
    name = ts_repo_with_change(repo, {"a.test.ts": TS_TEST, "b.spec.ts": TS_TEST})
    env = fake_npx(tmp_path, {"report": report(
        (ts_file(repo, name, "a.test.ts"), [("one", "passed"), ("two", "passed")]),
        (ts_file(repo, name, "b.spec.ts"), [("three", "passed")]))})
    code, out = run(repo, "test", env=env)
    assert code == 0, out


def test_typescript_failure_fails(repo, tmp_path):
    name = ts_repo_with_change(repo)
    env = fake_npx(tmp_path, {"exit": 1, "report": report(
        (ts_file(repo, name, "greet.test.ts"), [("ok", "failed")]))})
    code, out = run(repo, "test", env=env)
    assert code != 0


def test_typescript_test_file_not_run_fails(repo, tmp_path):
    name = ts_repo_with_change(repo, {"a.test.ts": TS_TEST, "b.test.ts": TS_TEST})
    env = fake_npx(tmp_path, {"report": report(
        (ts_file(repo, name, "a.test.ts"), [("ok", "passed")]))})
    code, out = run(repo, "test", env=env)
    assert code != 0
    assert "b.test.ts" in out and "did not run" in out


def test_typescript_skipped_test_fails(repo, tmp_path):
    name = ts_repo_with_change(repo)
    env = fake_npx(tmp_path, {"report": report(
        (ts_file(repo, name, "greet.test.ts"), [("ok", "passed"), ("rejects blank", "skipped")]))})
    code, out = run(repo, "test", env=env)
    assert code != 0
    assert "rejects blank" in out


def test_typescript_runner_missing_fails(repo, tmp_path):
    ts_repo_with_change(repo)
    env = fake_npx(tmp_path, {"no_report": True})
    code, out = run(repo, "test", env=env)
    assert code != 0
    assert "npm ci" in out


# --- 11-12: Python runs that config quietly changed ---------------------------------------

def test_python_deselected_test_fails(repo):
    name = new_change(repo, "greet", {"test_greet.py": PY_TWO})
    approve(repo, name)
    (repo / "conftest.py").write_text(
        "def pytest_collection_modifyitems(config, items):\n"
        "    items[:] = [i for i in items if i.name != 'test_two']\n"
    )
    code, out = run(repo, "test")
    assert code != 0
    assert "test_two" in out


def test_python_skipped_test_fails(repo):
    name = new_change(repo, "greet", {"test_greet.py": PY_TWO})
    approve(repo, name)
    (repo / "conftest.py").write_text(
        "import pytest\n\n\n"
        "def pytest_collection_modifyitems(config, items):\n"
        "    for item in items:\n"
        "        if item.name == 'test_two':\n"
        "            item.add_marker(pytest.mark.skip(reason='quiet'))\n"
    )
    code, out = run(repo, "test")
    assert code != 0
    assert "test_two" in out


# --- 13: a test in the wrong language -----------------------------------------------------

def test_foreign_test_file_fails_check(repo):
    ts_repo_with_change(repo, {"greet.test.ts": TS_TEST, "test_a.py": "def test_a():\n    pass\n"})
    code, out = run(repo, "check")
    assert code != 0
    assert "test_a.py" in out and "typescript" in out


# --- 14-17: the lock, the edit log, the hook and pr-check ---------------------------------

def test_hook_logs_typescript_edit(repo):
    name = ts_repo_with_change(repo)
    target = repo / "tests" / "acceptance" / name / "greet.test.ts"
    code, _ = hook(repo, "Edit", file_path=str(target))
    assert code == 0
    log = repo / ".sdlc" / "acceptance-edits.jsonl"
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    assert entries and entries[-1]["change"] == name


def test_lock_covers_typescript_tests(repo):
    settings(repo, 'acceptance_lock = true\nlanguage = "typescript"\n')
    name = new_change(repo, "greet", {"greet.test.ts": TS_TEST})
    approve(repo, name)
    target = repo / "tests" / "acceptance" / name / "greet.test.ts"
    assert hook(repo, "Write", file_path=str(target))[0] == 2
    assert run(repo, "lock", name)[0] == 0
    assert run(repo, "check")[0] == 0
    target.write_text(TS_TEST + "// changed\n")
    code, out = run(repo, "check")
    assert code != 0 and "changed since they were locked" in out


def test_pr_check_flags_typescript_edit(repo):
    name = ts_repo_with_change(repo)
    start_git(repo)
    (repo / "tests" / "acceptance" / name / "greet.test.ts").write_text(TS_TEST + "// edited\n")
    commit(repo)
    code, out = run(repo, "pr-check", "main")
    assert "already approved" in out and name in out


@pytest.mark.parametrize("language, config", [
    ("typescript", "vitest.config.ts"),
    ("python", "conftest.py"),
])
def test_pr_check_warns_on_runner_config(repo, language, config):
    settings(repo, f'language = "{language}"\n')
    start_git(repo)
    (repo / config).write_text("// config\n" if config.endswith(".ts") else "# config\n")
    commit(repo)
    code, out = run(repo, "pr-check", "main")
    assert "test-runner config" in out and config in out


# --- 18-20: CI, the example and the docs ------------------------------------------------

def test_ci_sets_up_node_for_typescript():
    workflow = (REPO / ".github" / "workflows" / "sdlc-gates.yml").read_text()
    assert "gate.py language" in workflow
    steps = workflow.split("\n      - ")
    node = [s for s in steps if "actions/setup-node" in s]
    npm = [s for s in steps if "npm ci" in s]
    assert node and npm
    assert all("if:" in s and "typescript" in s for s in node + npm)


def test_typescript_example_ships():
    example = REPO / "docs" / "examples" / "greet-ts"
    change = example / "changes" / "0001-greet"
    for f in ("intent.md", "spec.md"):
        assert "Status: draft" in (change / f).read_text()
    assert (change / "plan.md").is_file()
    tests = list((example / "tests" / "acceptance" / "0001-greet").glob("*.test.ts"))
    assert tests
    package = json.loads((example / "package.json").read_text())
    assert "vitest" in package.get("devDependencies", {})
    toml = tomllib.loads((example / "sdlc.toml").read_text())
    assert toml.get("language") == "typescript"


def test_docs_name_languages():
    guide = (REPO / "docs" / "sdlc.md").read_text()
    assert "\n## Languages" in guide
    lower = guide.lower()
    assert "python" in lower and "typescript" in lower and "add a language" in lower
    assert "`language`" in (REPO / "AGENTS.md").read_text()
