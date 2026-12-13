#!/usr/bin/env python3
"""SDLC gates for an AI-native repo. Standard library only (Python 3.11+).

Every change lives in changes/<NNNN-slug>/ with intent.md, spec.md and plan.md, and its
acceptance tests live in tests/acceptance/<NNNN-slug>/.

    python scripts/gate.py new <slug>       scaffold a change from docs/templates/
    python scripts/gate.py check            run in CI: fails if a gate is not met
    python scripts/gate.py test             run the acceptance tests of approved changes
    python scripts/gate.py pr-check <base>  run in CI on a PR: docs-only, or an approved change
    python scripts/gate.py lock <change>    a HUMAN runs this (only when the lock is on)
    python scripts/gate.py language         print the repo's language (python or typescript)

Two modes, set in sdlc.toml:

- acceptance_lock = false (default): Anthropic's AI-native SDLC playbook as written. A human
  approves the spec; reviewers check that approved acceptance tests were not changed. The
  gates only WARN about such edits, and the Claude Code hook logs them.
- acceptance_lock = true: the VibeOps experiment. Approved acceptance tests are pinned by
  hash. Editing them fails the gate, and the hook blocks the agent.

sdlc.toml also sets `language` (python by default, or typescript). It decides which files in
an acceptance folder are tests and which runner `gate.py test` uses.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGES = ROOT / "changes"
ACCEPTANCE = ROOT / "tests" / "acceptance"
TEMPLATES = ROOT / "docs" / "templates"
SETTINGS = ROOT / "sdlc.toml"
LOCK_NAME = "acceptance.lock"
REQUIRED = ("intent.md", "spec.md")
STATUSES = ("draft", "approved", "done")
APPROVED = ("approved", "done")
OWNER_RE = re.compile(r"^\**owner \(human\):\**\s*@[A-Za-z0-9]", re.IGNORECASE | re.MULTILINE)
STATUS_RE = re.compile(r"^\s*\**status\**\s*:\s*\**\s*([a-z]+)", re.IGNORECASE | re.MULTILINE)
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

RULE_FILES = {"AGENTS.md", "CLAUDE.md", "REVIEW.md", "sdlc.toml"}
RULE_DIRS = (".claude/", ".github/", "scripts/", "docs/templates/", "evals/")
NEVER_DOCS = ("changes/", "tests/", ".sdlc/")
EDIT_LOG = ".sdlc/acceptance-edits.jsonl"

# One entry per supported language. To add a language, add an entry here (its test-file
# patterns, its runner config files) and teach `run_tests` its runner and report format.
_TS_EXTS = ("ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs")
LANGUAGES = {
    "python": {
        "tests": ("test_*.py", "*_test.py"),
        "config": ("conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"),
    },
    "typescript": {
        "tests": tuple(f"*.{kind}.{ext}" for ext in _TS_EXTS for kind in ("test", "spec")),
        "config": ("vitest.config.*", "vite.config.*", "vitest.workspace.*", "package.json"),
    },
}
DEFAULT_LANGUAGE = "python"


# --- settings ---------------------------------------------------------------------------

def lock_enabled() -> bool:
    """True only if sdlc.toml sets acceptance_lock = true. Missing or unreadable: off."""
    try:
        return tomllib.loads(SETTINGS.read_text(encoding="utf-8")).get("acceptance_lock") is True
    except (OSError, tomllib.TOMLDecodeError):
        return False


class SettingsError(Exception):
    """sdlc.toml can't be read, or names a language the gate does not support."""


def language() -> str:
    """The repo's language from sdlc.toml. No file or no key means python."""
    if not SETTINGS.is_file():
        return DEFAULT_LANGUAGE
    try:
        settings = tomllib.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        raise SettingsError("sdlc.toml can't be read, so the language is unknown.") from None
    value = settings.get("language", DEFAULT_LANGUAGE)
    name = value.strip().lower() if isinstance(value, str) else None
    if name not in LANGUAGES:
        raise SettingsError(
            f"sdlc.toml: language '{value}' is not supported. Supported: {', '.join(LANGUAGES)}."
        )
    return name


def language_or_none() -> str | None:
    try:
        return language()
    except SettingsError:
        return None


def mode_name() -> str:
    return "acceptance lock ON (VibeOps experiment)" if lock_enabled() else "playbook (acceptance lock off)"


def warn(message: str) -> None:
    # The "::warning::" prefix shows as an annotation in GitHub Actions; it reads fine locally.
    print(f"::warning::{message}")


# --- changes ----------------------------------------------------------------------------

def parse_status(text: str) -> str | None:
    m = STATUS_RE.search(text)
    return m.group(1).lower() if m else None


def spec_status(change: Path) -> str | None:
    spec = change / "spec.md"
    return parse_status(spec.read_text(encoding="utf-8")) if spec.is_file() else None


def intent_status(change: Path) -> str | None:
    """The intent's status. No intent.md, or no 'Status:' line, means draft."""
    intent = change / "intent.md"
    if not intent.is_file():
        return None
    return parse_status(intent.read_text(encoding="utf-8")) or "draft"


def has_owner(change: Path) -> bool:
    """The intent names a human owner: 'Owner (human):' followed by an @handle."""
    intent = change / "intent.md"
    return intent.is_file() and OWNER_RE.search(intent.read_text(encoding="utf-8")) is not None


def tests_hash(folder: Path) -> str:
    """One sha256 over every file's relative path and bytes (caches ignored)."""
    digest = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(f.relative_to(folder).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return digest.hexdigest()


def read_lock(change: Path) -> str | None:
    lock = change / LOCK_NAME
    if not lock.is_file():
        return None
    for line in lock.read_text(encoding="utf-8").splitlines():
        if line.startswith("sha256:"):
            return line.split(":", 1)[1].strip()
    return None


def is_test_file(path: Path, lang: str) -> bool:
    return any(fnmatch(path.name, pattern) for pattern in LANGUAGES[lang]["tests"])


def test_files(folder: Path, lang: str) -> list[Path]:
    """The test files of `lang` in an acceptance folder (helpers and fixtures are not)."""
    if not folder.is_dir():
        return []
    return sorted(
        p for p in folder.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and "node_modules" not in p.parts
        and is_test_file(p, lang)
    )


def has_tests(folder: Path) -> bool:
    return folder.is_dir() and any(p.is_file() and "__pycache__" not in p.parts for p in folder.rglob("*"))


def check_change(change: Path, warnings: list[str] | None = None) -> list[str]:
    """Problems that fail the gate. Lock findings go to `warnings` when the lock is off."""
    name = change.name
    problems = [f"{name}: missing {f}" for f in REQUIRED if not (change / f).is_file()]
    status = spec_status(change)
    if (change / "spec.md").is_file() and status not in STATUSES:
        problems.append(f"{name}: spec.md needs a 'Status:' line (one of {', '.join(STATUSES)})")
    if status not in APPROVED:
        return problems

    if (change / "intent.md").is_file():
        if intent_status(change) not in APPROVED:
            problems.append(
                f"{name}: spec is {status} but intent.md is not; a human must approve the intent too"
            )
        elif not has_owner(change):
            problems.append(f"{name}: approved intent.md must name a human owner ('Owner (human): @handle')")
    if not (change / "plan.md").is_file():
        problems.append(f"{name}: spec is {status} but there is no plan.md")
    tests = ACCEPTANCE / name
    if not has_tests(tests):
        problems.append(f"{name}: spec is {status} but tests/acceptance/{name}/ has no tests")
        return problems

    lang = language_or_none()
    if lang is not None:
        for other in (o for o in LANGUAGES if o != lang):
            for f in test_files(tests, other):
                problems.append(
                    f"{name}: {f.relative_to(ROOT).as_posix()} is a {other} test, "
                    f"but this repo's language is {lang}."
                )

    locked = read_lock(change)
    if lock_enabled():
        if locked is None:
            problems.append(
                f"{name}: acceptance tests are not locked. After a human approves the spec, "
                f"they run: python scripts/gate.py lock {name}"
            )
        elif locked != tests_hash(tests):
            problems.append(
                f"{name}: approved acceptance tests changed since they were locked. "
                "A human must review the change and lock again."
            )
    elif locked is not None and locked != tests_hash(tests) and warnings is not None:
        warnings.append(f"{name}: acceptance tests differ from {LOCK_NAME}. Reviewer: confirm a human agreed.")
    return problems


def all_changes() -> list[Path]:
    return sorted(p for p in CHANGES.iterdir() if p.is_dir()) if CHANGES.is_dir() else []


# --- commands ---------------------------------------------------------------------------

def cmd_check() -> int:
    print(f"Mode: {mode_name()}")
    try:
        lang = language()
    except SettingsError as e:
        print(f"\nGate failed:\n  ✗ {e}")
        return 1
    print(f"Language: {lang}")
    changes = all_changes()
    warnings: list[str] = []
    problems = [p for c in changes for p in check_change(c, warnings)]
    for c in changes:
        print(f"  {c.name}: {spec_status(c) or 'no status'}")
    for w in warnings:
        warn(w)
    if problems:
        print("\nGate failed:")
        print("\n".join(f"  ✗ {p}" for p in problems))
        return 1
    print(f"\nGate passed: {len(changes)} change(s) checked.")
    return 0


def cmd_test() -> int:
    """Run acceptance tests for approved or done changes. Drafts are expected to fail.

    The runner's exit code is not enough: config outside the acceptance folder can stop
    tests from running. So the gate asks the runner for a report and checks that every
    test file ran, every test in it passed and (Python) every test it can see was run.
    """
    try:
        lang = language()
    except SettingsError as e:
        print(e)
        return 1
    changes = [c for c in all_changes() if spec_status(c) in APPROVED and has_tests(ACCEPTANCE / c.name)]
    if not changes:
        print("No approved changes with acceptance tests yet.")
        return 0
    folders = [f"tests/acceptance/{c.name}/" for c in changes]

    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / ("report.xml" if lang == "python" else "report.json")
        code, results = run_tests(lang, folders, report)
    if results is None:
        print(RUNNER_MISSING[lang])
        return code or 1

    problems = [p for c in changes for p in check_results(c, lang, results)]
    if problems:
        print("\nAcceptance tests did not all run and pass:")
        print("\n".join(f"  ✗ {p}" for p in problems))
        return code or 1
    if code:
        runner = "pytest" if lang == "python" else "Vitest"
        print(f"\n{runner} exited with code {code}, though every acceptance test in the report "
              "passed. See its output above.")
        return code
    count = sum(len(test_files(ACCEPTANCE / c.name, lang)) for c in changes)
    print(f"\nAcceptance tests ran and passed: {count} file(s) in {len(changes)} approved change(s).")
    return 0


RUNNER_MISSING = {
    "python": "Could not run pytest, or it wrote no report. Install it first (pip install pytest).",
    "typescript": "Could not run Vitest. Install the project's dependencies first (npm ci).",
}

# results: {resolved test file path: [(test name, passed?, status)]}
Results = dict[Path, list[tuple[str, bool, str]]]


def run_tests(lang: str, folders: list[str], report: Path) -> tuple[int, Results | None]:
    """Run the language's runner on the folders. Returns its exit code and the parsed report."""
    if lang == "python":
        cmd = [sys.executable, "-m", "pytest", "-q", "-o", "junit_family=xunit1",
               f"--junitxml={report}", *folders]
    else:
        # --dir keeps Vitest inside tests/acceptance/. Its folder arguments are only
        # substring filters, so without it docs/examples/greet-ts/tests/acceptance/... ran too.
        cmd = ["npx", "--no-install", "vitest", "run", "--reporter=json",
               f"--outputFile={report}", "--dir=tests/acceptance", *folders]
    try:
        code = subprocess.call(cmd, cwd=ROOT)
    except OSError:
        return 127, None
    if not report.is_file():
        return code, None
    try:
        return code, (read_junit(report) if lang == "python" else read_vitest(report))
    except (ET.ParseError, json.JSONDecodeError, KeyError, TypeError, AttributeError):
        return code, None


def read_junit(report: Path) -> Results:
    """pytest's xunit1 report. Its `file` is relative to pytest's rootdir."""
    results: Results = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        file = case.get("file")
        if not file:
            continue
        bad = [child.tag for child in case if child.tag in ("failure", "error", "skipped")]
        status = bad[0] if bad else "passed"
        results.setdefault(Path(file), []).append((case.get("name", ""), not bad, status))
    return results


def read_vitest(report: Path) -> Results:
    """Vitest's JSON report. It names files by absolute path."""
    results: Results = {}
    for entry in json.loads(report.read_text(encoding="utf-8"))["testResults"]:
        tests = results.setdefault(Path(entry["name"]).resolve(), [])
        for a in entry.get("assertionResults", []):
            status = a.get("status", "unknown")
            tests.append((a.get("title") or a.get("fullName", ""), status == "passed", status))
    return results


def reported(path: Path, results: Results) -> list[tuple[str, bool, str]] | None:
    """The report's tests for one acceptance test file, matching resolved or relative paths."""
    if path.resolve() in results:
        return results[path.resolve()]
    rel = path.relative_to(ROOT).as_posix()
    for key, tests in results.items():
        k = key.as_posix()
        if not key.is_absolute() and (rel == k or rel.endswith("/" + k)):
            return tests
    return None


def python_test_names(path: Path) -> set[str]:
    """test_* functions, and test_* methods of Test* classes, that `ast` can see."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return set()
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    names = {n.name for n in tree.body if isinstance(n, funcs) and n.name.startswith("test_")}
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name.startswith("Test")):
        methods = [n for n in cls.body if isinstance(n, funcs)]
        if any(m.name == "__init__" for m in methods):
            continue  # pytest does not collect such classes
        names |= {m.name for m in methods if m.name.startswith("test_")}
    return names


def check_results(change: Path, lang: str, results: Results) -> list[str]:
    """Problems with one approved change's test run, naming the change, file and test."""
    problems = []
    for path in test_files(ACCEPTANCE / change.name, lang):
        rel = path.relative_to(ROOT).as_posix()
        tests = reported(path, results)
        if not tests:
            problems.append(f"{change.name}: {rel} did not run. Check the test-runner config.")
            continue
        for test, passed, status in tests:
            if not passed:
                problems.append(f"{change.name}: {rel}: test '{test}' did not pass ({status}).")
        if lang == "python":
            ran = {test.split("[", 1)[0] for test, _, _ in tests}
            for missing in sorted(python_test_names(path) - ran):
                problems.append(
                    f"{change.name}: {rel}: test '{missing}' did not run. Check the test-runner config."
                )
    return problems


def is_rule_file(path: str) -> bool:
    return path in RULE_FILES or path.startswith(RULE_DIRS)


def is_docs_file(path: str) -> bool:
    if is_rule_file(path) or path.startswith(NEVER_DOCS):
        return False
    return path.endswith((".md", ".txt")) or path.startswith("docs/") or path == "LICENSE"


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def changed_files(base: str) -> list[str] | None:
    p = git("diff", "--name-only", f"{base}...HEAD")
    if p.returncode != 0:
        print(p.stderr.strip() or f"git diff against {base} failed.")
        return None
    return [line for line in p.stdout.splitlines() if line]


def status_at(base: str, name: str) -> str | None:
    """The change's spec status on the base branch (None if it did not exist there)."""
    p = git("show", f"{base}:changes/{name}/spec.md")
    return parse_status(p.stdout) if p.returncode == 0 else None


def edit_log_changes(base: str) -> tuple[list[str], int]:
    """Lines this PR added to the edit log, and how many it removed."""
    p = git("diff", "--unified=0", f"{base}...HEAD", "--", EDIT_LOG)
    added, removed = [], 0
    for line in p.stdout.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            added.append(line[1:])
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return added, removed


def runner_config_files(files: list[str], lang: str) -> list[str]:
    """Changed files that configure the language's test runner."""
    found = []
    for f in files:
        name = f.rsplit("/", 1)[-1]
        if f.startswith("tests/acceptance/") and name == "conftest.py":
            continue  # part of an acceptance folder, so the lock and review already cover it
        if any(fnmatch(name, pattern) for pattern in LANGUAGES[lang]["config"]):
            found.append(f)
    return found


def cmd_pr_check(base: str) -> int:
    """Docs-only PRs pass. Any other PR needs an approved change folder."""
    try:
        language()
    except SettingsError as e:
        print(f"Mode: {mode_name()}\nPR check failed:\n  ✗ {e}")
        return 1
    files = changed_files(base)
    if files is None:
        return 2
    print(f"Mode: {mode_name()}")
    if not files:
        print("No changed files.")
        return 0

    problems: list[str] = []
    warnings: list[str] = []

    # Acceptance tests of a change that was already approved on the base branch.
    edited = sorted({
        f.split("/")[2] for f in files
        if f.startswith("tests/acceptance/") and f.count("/") >= 3
        and status_at(base, f.split("/")[2]) in APPROVED
    })
    for name in edited:
        message = f"{name}: this PR edits acceptance tests that were already approved"
        if lock_enabled():
            problems.append(message + ". A human must review and lock again.")
        else:
            warnings.append(message + ". Reviewer: confirm a human agreed (see REVIEW.md).")

    # The hook's log of agent edits to approved acceptance tests (committed with the PR).
    if EDIT_LOG in files:
        added, removed = edit_log_changes(base)
        for entry in added:
            warnings.append(f"agent edit to approved acceptance tests logged in {EDIT_LOG}: {entry}")
        if removed:
            warnings.append(f"{removed} line(s) were removed from {EDIT_LOG}. The log is append-only.")

    # Runner config can stop acceptance tests from running without touching them.
    config = runner_config_files(files, language())
    if config:
        warnings.append(
            f"this PR changes test-runner config ({', '.join(config)}). "
            "Reviewer: check it does not stop acceptance tests from running."
        )

    if not problems and all(is_docs_file(f) for f in files):
        print(f"docs-only PR ({len(files)} file(s)): needs review, no change folder.")
        return 0

    other = [f for f in files if not is_docs_file(f) and not f.startswith("changes/")]
    rules = [f for f in other if is_rule_file(f)]
    touched = sorted({f.split("/")[1] for f in files if f.startswith("changes/") and f.count("/") >= 2})
    names = [n for n in touched if (CHANGES / n).is_dir()]  # deleted folders don't count
    if not names:
        what = ", ".join(rules[:3]) if rules else ", ".join(other[:3]) or "a change folder"
        problems.append(
            f"this PR changes {what} but includes no change folder under changes/ (deleted folders don't count)"
        )
    for name in names:
        change = CHANGES / name
        status = spec_status(change)
        if status not in APPROVED:
            step = "approve and lock it" if lock_enabled() else "approve it"
            problems.append(f"{name}: spec is {status or 'missing a status'}; a human must {step}")
        else:
            problems.extend(check_change(change, warnings))

    for w in warnings:
        warn(w)
    if problems:
        print("PR check failed:")
        print("\n".join(f"  ✗ {p}" for p in problems))
        return 1
    print(f"PR check passed: {len(files)} file(s), change(s): {', '.join(names)}.")
    return 0


def find_change(arg: str) -> Path | None:
    exact = CHANGES / arg
    if exact.is_dir():
        return exact
    matches = sorted(p for p in CHANGES.glob(f"*-{arg}") if p.is_dir())
    return matches[0] if len(matches) == 1 else None


def cmd_lock(arg: str) -> int:
    if not lock_enabled():
        print("The acceptance lock is off (sdlc.toml). Set acceptance_lock = true to use it.")
        return 1
    change = find_change(arg)
    if change is None:
        print(f"No single change matches '{arg}' in changes/.")
        return 2
    if spec_status(change) not in APPROVED:
        print(f"{change.name}: set 'Status: approved' in spec.md first. Locking is the approval step.")
        return 1
    tests = ACCEPTANCE / change.name
    if not has_tests(tests):
        print(f"{change.name}: no tests in tests/acceptance/{change.name}/ to lock.")
        return 1
    digest = tests_hash(tests)
    (change / LOCK_NAME).write_text(
        "# Written by a human with `python scripts/gate.py lock`. Agents must not edit this file.\n"
        f"sha256: {digest}\n",
        encoding="utf-8",
    )
    print(f"Locked {change.name} acceptance tests at {digest[:12]}.")
    return 0


def cmd_new(slug: str) -> int:
    if not SLUG_RE.match(slug):
        print("Use a short lower-case slug, e.g. 'export-csv'.")
        return 2
    CHANGES.mkdir(exist_ok=True)
    numbers = [int(p.name[:4]) for p in CHANGES.iterdir() if p.is_dir() and p.name[:4].isdigit()]
    name = f"{(max(numbers) + 1) if numbers else 1:04d}-{slug}"
    change = CHANGES / name
    change.mkdir()
    for template in ("intent.md", "spec.md", "plan.md"):
        text = (TEMPLATES / template).read_text(encoding="utf-8").replace("{{change}}", name)
        (change / template).write_text(text, encoding="utf-8")
    (ACCEPTANCE / name).mkdir(parents=True, exist_ok=True)
    print(f"Created changes/{name}/ and tests/acceptance/{name}/. Start with intent.md.")
    return 0


def cmd_language() -> int:
    try:
        print(language())
    except SettingsError as e:
        print(e)
        return 1
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 1 and argv[0] in ("check", "test", "language"):
        return {"check": cmd_check, "test": cmd_test, "language": cmd_language}[argv[0]]()
    if len(argv) == 2 and argv[0] in ("lock", "new", "pr-check"):
        return {"lock": cmd_lock, "new": cmd_new, "pr-check": cmd_pr_check}[argv[0]](argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
