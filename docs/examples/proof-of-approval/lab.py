"""A made-up repo in a temp folder: a person called ada, an agent, and one approved change."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path[:0] = [str(HERE), str(REPO / "scripts")]

import approval  # noqa: E402
from throwaway_keys import Key  # noqa: E402

CHANGE = "0001-greet"
SPEC = f"changes/{CHANGE}/spec.md"
TEST = f"tests/acceptance/{CHANGE}/test_greet.py"
RECORD, SIG = f"changes/{CHANGE}/approval.txt", f"changes/{CHANGE}/approval.txt.sig"


class Lab:
    """`main` is protected and lists ada's key. `work` is the agent's branch, checked out."""

    def __init__(self, hardware: bool = True, policy: str = "", commit_seed: str = "1"):
        self._tmp = tempfile.TemporaryDirectory(prefix="approval-lab-")
        self.folder = Path(self._tmp.name) / "repo"
        self.folder.mkdir()
        self.ada, self.agent = Key(hardware), Key(hardware)
        # No settings from the machine: not its git identity, hooks, signing or line endings.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1",
                        GIT_AUTHOR_NAME="agent", GIT_AUTHOR_EMAIL="agent@example.invalid",
                        GIT_COMMITTER_NAME="agent", GIT_COMMITTER_EMAIL="agent@example.invalid")
        self.git("init", "-q", "-b", "main")
        self.write("README.md", f"A made-up repo, number {commit_seed}.\n")
        self.commit("first commit")
        for name in ("scripts/approval.py", "scripts/gate.py", "AGENTS.md", "sdlc.toml", ".github/CODEOWNERS"):
            (self.folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / name, self.folder / name)
        self.write(approval.SIGNERS, policy + self.ada.signer_line("ada"))
        self.commit("the machinery, and ada's key")
        self.git("switch", "-q", "-c", "work")
        self.add_change()

    def __enter__(self) -> Lab:
        return self

    def __exit__(self, *_) -> None:
        self._tmp.cleanup()

    # --- small helpers -------------------------------------------------------------------
    def git(self, *args: str, **env: str) -> str:
        p = subprocess.run(["git", *args], cwd=self.folder, env={**self.env, **env}, capture_output=True, text=True)
        assert p.returncode == 0, f"git {args}: {p.stderr}"
        return p.stdout.strip()

    def commit(self, message: str = "work", **env: str) -> None:
        self.git("add", "-A", "-f")
        self.git("commit", "-q", "--allow-empty", "-m", message, **env)

    def read(self, path: str) -> str:
        return (self.folder / path).read_bytes().decode()

    def write(self, path: str, text: str | bytes) -> None:
        target = self.folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text if isinstance(text, bytes) else text.encode())

    def edit(self, path: str, old: str, new: str) -> None:
        text = self.read(path)
        assert old in text, f"{old!r} is not in {path}"
        self.write(path, text.replace(old, new, 1))

    # --- the story -----------------------------------------------------------------------
    def add_change(self, change: str = CHANGE) -> None:
        """The repo's own greet example, with ada named and the status lines set."""
        example = REPO / "docs" / "examples" / "greet"
        for part in (f"changes/{CHANGE}", f"tests/acceptance/{CHANGE}"):
            shutil.copytree(example / part, self.folder / part.replace(CHANGE, change),
                            ignore=shutil.ignore_patterns("__pycache__"))
        self.edit(f"changes/{change}/intent.md", "**Owner (human):** @", "**Owner (human):** @ada")
        for name in ("intent.md", "spec.md"):
            self.edit(f"changes/{change}/{name}", "Status: draft", "Status: approved")
        self.commit(f"draft {change}")

    def sign(self, key: Key | None = None, change: str = CHANGE, name: str = "ada", base: str = "main",
             namespace: str = approval.NAMESPACE, flags: int = 1, **fields) -> None:
        """Write and commit a signed approval of what is committed now.

        This is what `approval.py sign` writes. Attacks use it with other keys and fields.
        """
        view = approval.View(approval.Repo(self.folder), base, "HEAD")
        record = approval.Record(view.repo_id, change, name, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 view.previous(change), view.covered(change), view.protected_edits())
        for field, value in fields.items():
            setattr(record, field, value)
        data = record.render()
        self.write(f"changes/{change}/approval.txt", data)
        self.write(f"changes/{change}/approval.txt.sig", (key or self.ada).sign(data, namespace, flags))
        self.commit(f"approval of {change}")

    def merge(self) -> None:
        """Merge `work` into main, then start a new branch from it."""
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "work")
        self.git("switch", "-q", "work")
        self.git("reset", "-q", "--hard", "main")

    def verify(self, *args: str, base: str = "main", script_from: str = "main") -> dict:
        """What CI would say: take the script from `script_from` (main), run it on the branch."""
        script = Path(self._tmp.name) / "trusted-approval.py"
        script.write_text(self.git("show", f"{script_from}:scripts/approval.py") + "\n", encoding="utf-8")
        p = subprocess.run([sys.executable, "-I", str(script), "verify", *args, "--json", "--base", base],
                           cwd=self.folder, env=self.env, capture_output=True, text=True)
        if p.returncode == 2:
            return {"ok": False, "verdicts": [{"ok": False, "kind": "cannot check", "message": p.stdout.strip()}]}
        return json.loads(p.stdout)

    def request(self, change: str = CHANGE) -> str:
        """What the person sees before they approve."""
        p = subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "approval.py"), "request", change, "--base", "main"],
                           cwd=self.folder, env=self.env, capture_output=True, text=True, encoding="utf-8")
        return p.stdout + p.stderr
