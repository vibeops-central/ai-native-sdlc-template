#!/usr/bin/env python3
"""Proof that a person approved a change. Standard library and git only (Python 3.11+).

`Status: approved` is only a line of text, and an agent can type it. This script checks for
something an agent can't type: a signature by a key that is listed on main, over the exact
bytes of the intent, the spec and the acceptance tests.

    approval.py request <change>                      show a person what they would approve
    approval.py sign <change> --as NAME --key FILE    the PERSON runs this, never an agent
    approval.py verify [<change>] [--json]            pass or fail with the reason, for CI

Options for all three: --base (default origin/main), --head (default HEAD), --repo (default:
the current folder).

Who may approve is read from .sdlc/allowed_signers on --base, never from the pull request.
One line per key, in the format ssh-keygen uses:

    ada namespaces="sdlc-approval" sk-ssh-ed25519@openssh.com AAAA...

By default only hardware keys count (key types that start with "sk-"), because only they
record that somebody touched them. The line "# policy: passphrase-keys-ok" also lets plain
ssh-ed25519 keys count. That is weaker: anything that can use the key can approve.

Main can also list approvals that no longer count in .sdlc/withdrawn_approvals. Without that, a newer
approval that was removed by rewriting the branch can't be seen, and an older one passes.

Everything is read from git commits, not from the working folder, and nothing from the pull
request is ever run. In CI, run main's copy of this file, never the pull request's copy.
It can't help if an agent can use the person's key, or can push to main.
docs/examples/proof-of-approval/README.md lists what it stops and what it does not.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

NAMESPACE = "sdlc-approval"
SIGNERS = ".sdlc/allowed_signers"
WITHDRAWN = ".sdlc/withdrawn_approvals"  # on main: approvals that no longer count, one sha256 a line
RECORD, SIGNATURE = "approval.txt", "approval.txt.sig"
SOFT_KEYS_OK = "# policy: passphrase-keys-ok"
CHANGES, TESTS = "changes/", "tests/acceptance/"
CHANGE_RE = re.compile(r"\d{4}-[a-z0-9][a-z0-9-]*")
STATUS_RE = re.compile(r"^\s*\**status\**\s*:\s*\**\s*([a-z]+)", re.IGNORECASE | re.MULTILINE)
APPROVED = ("approved", "done")
MAX_SIZE = 64 * 1024  # an approval record or signature is never this big

# Files that decide who may approve, or what agents and gates do. gate.py calls most of these
# "rule files". A pull request may change them only if the person was shown that and signed it.
PROTECTED_FILES = {"review.md", "sdlc.toml", SIGNERS, WITHDRAWN}
PROTECTED_ANYWHERE = {"agents.md", "claude.md", "claude.local.md", ".mcp.json", ".gitattributes"}  # these work in any folder
PROTECTED_DIRS_ANYWHERE = (".claude/",)  # and so do these: Claude Code also reads src/.claude/
PROTECTED_DIRS = (".claude/", ".github/", "scripts/", "docs/templates/", "evals/")

# Cyrillic and Greek letters that look like Latin ones. Short on purpose: it catches the
# usual trick, not every look-alike in Unicode.
LOOKALIKES = str.maketrans("аеорсухіѕјԁһӏВЕКМНОРСТХАαορνΑΒΕΗΙΚΜΝΟΡΤΧ",
                           "aeopcyxisjdhlBEKMHOPCTXAaopvABEHIKMNOPTX")


class Problem(Exception):
    """A reason to say no. `kind` groups reasons: see `Verdict.kind`."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class CannotCheck(Exception):
    """The check itself could not run. CI must treat this as a failure (exit code 2)."""


# --- signatures: ssh-keygen's format (OpenSSH PROTOCOL.sshsig and PROTOCOL.u2f) -----------
#
# Verified here instead of by calling `ssh-keygen -Y verify`, for two reasons. Many released
# versions of ssh-keygen accept a hardware-key signature without checking the "was touched"
# flag, and a stand-in ssh-keygen on the PATH could say yes to anything. Only public data is
# handled, so timing leaks don't matter.

_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, -1, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _ed_add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    e, f = (y1 - x1) * (y2 - x2) % _P, (y1 + x1) * (y2 + x2) % _P
    c, d = 2 * t1 * t2 * _D % _P, 2 * z1 * z2 % _P
    e, f, g, h = f - e, d - c, d + c, f + e
    return e * f % _P, g * h % _P, f * g % _P, e * h % _P


def _ed_mul(n, point):
    result = (0, 1, 1, 0)
    while n:
        if n & 1:
            result = _ed_add(result, point)
        point = _ed_add(point, point)
        n >>= 1
    return result


def _ed_point(raw: bytes):
    """Decode a point (RFC 8032, 5.1.3). None if it is not one."""
    if len(raw) != 32:
        return None
    y = int.from_bytes(raw, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, -1, _P) % _P
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P or (x == 0 and sign):
        return None
    if x & 1 != sign:
        x = _P - x
    return x, y, 1, x * y % _P


_G = _ed_point((4 * pow(5, -1, _P) % _P).to_bytes(32, "little"))


def ed25519_ok(public: bytes, message: bytes, signature: bytes) -> bool:
    """RFC 8032 Ed25519 verification."""
    if len(signature) != 64:
        return False
    key, r = _ed_point(public), _ed_point(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if key is None or r is None or s >= _L:
        return False
    h = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % _L
    left, right = _ed_mul(s, _G), _ed_add(r, _ed_mul(h, key))
    return ((left[0] * right[2] - right[0] * left[2]) % _P == 0
            and (left[1] * right[2] - right[1] * left[2]) % _P == 0)


_P256 = 2**256 - 2**224 + 2**192 + 2**96 - 1
_N256 = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_B256 = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_G256 = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
         0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _p256_add(a, b):
    if a is None or b is None:
        return a or b
    if a[0] == b[0]:
        if (a[1] + b[1]) % _P256 == 0:
            return None
        slope = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, _P256)
    else:
        slope = (b[1] - a[1]) * pow(b[0] - a[0], -1, _P256)
    x = (slope * slope - a[0] - b[0]) % _P256
    return x, (slope * (a[0] - x) - a[1]) % _P256


def _p256_mul(n, point):
    result = None
    while n:
        if n & 1:
            result = _p256_add(result, point)
        point = _p256_add(point, point)
        n >>= 1
    return result


def p256_ok(public: bytes, message: bytes, r: int, s: int) -> bool:
    """ECDSA P-256 with SHA-256 (the key type Touch ID and older security keys use)."""
    if len(public) != 65 or public[0] != 4 or not (0 < r < _N256 and 0 < s < _N256):
        return False
    q = int.from_bytes(public[1:33], "big"), int.from_bytes(public[33:], "big")
    if max(q) >= _P256 or (q[1] ** 2 - (q[0] ** 3 - 3 * q[0] + _B256)) % _P256:
        return False
    w = pow(s, -1, _N256)
    e = int.from_bytes(hashlib.sha256(message).digest(), "big")
    point = _p256_add(_p256_mul(e * w % _N256, _G256), _p256_mul(r * w % _N256, q))
    return point is not None and point[0] % _N256 == r


class Reader:
    """Reads SSH wire format. Anything short or left over is an error."""

    def __init__(self, data: bytes):
        self.data = data

    def take(self, n: int) -> bytes:
        if n > len(self.data):
            raise ValueError("too short")
        out, self.data = self.data[:n], self.data[n:]
        return out

    def u32(self) -> int:
        return int.from_bytes(self.take(4), "big")

    def string(self) -> bytes:
        return self.take(self.u32())

    def end(self) -> None:
        if self.data:
            raise ValueError("unexpected extra bytes")


def ssh_string(data: bytes) -> bytes:
    return len(data).to_bytes(4, "big") + data


@dataclass
class Signature:
    key: bytes        # the public key, in SSH wire format
    key_type: str
    namespace: str
    valid: bool       # the maths checks out for this message and this key
    touched: bool     # hardware keys only: somebody touched the key
    verified: bool    # hardware keys only: the key also checked a PIN or a fingerprint


ARMOR = re.compile(rb"-----BEGIN SSH SIGNATURE-----\n([A-Za-z0-9+/=\n]+)\n-----END SSH SIGNATURE-----\n?")


def read_signature(armored: bytes, message: bytes) -> Signature:
    """Parse an `ssh-keygen -Y sign` signature and check it against `message`."""
    match = ARMOR.fullmatch(armored)
    if not match:
        raise ValueError("not an SSH signature")
    blob = Reader(base64.b64decode(match.group(1).replace(b"\n", b""), validate=True))
    if blob.take(6) != b"SSHSIG" or blob.u32() != 1:
        raise ValueError("not a version 1 SSH signature")
    key, namespace, reserved, algo, sig = (blob.string() for _ in range(5))
    blob.end()
    if algo not in (b"sha256", b"sha512"):
        raise ValueError("unknown hash")
    digest = hashlib.new(algo.decode(), message).digest()
    signed = b"SSHSIG" + b"".join(map(ssh_string, (namespace, reserved, algo, digest)))

    pub, sig = Reader(key), Reader(sig)
    kind = pub.string()
    if sig.string() != kind:
        raise ValueError("the key type and the signature type differ")
    flags = 0
    if kind == b"ssh-ed25519":
        public, raw = pub.string(), sig.string()
        ok = ed25519_ok(public, signed, raw)
    elif kind in (b"sk-ssh-ed25519@openssh.com", b"sk-ecdsa-sha2-nistp256@openssh.com"):
        ed = kind.startswith(b"sk-ssh-ed25519")
        if not ed and pub.string() != b"nistp256":
            raise ValueError("unknown curve")
        public, application, raw = pub.string(), pub.string(), sig.string()
        flags, counter = sig.take(1)[0], sig.take(4)
        told = (hashlib.sha256(application).digest() + bytes([flags]) + counter
                + hashlib.sha256(signed).digest())
        if ed:
            ok = ed25519_ok(public, told, raw)
        else:
            pair = Reader(raw)
            r, s = (int.from_bytes(pair.string(), "big") for _ in range(2))
            pair.end()
            ok = p256_ok(public, told, r, s)
    else:
        raise ValueError(f"key type {visible(kind.decode('ascii', 'replace'))} is not supported")
    pub.end()
    sig.end()
    return Signature(key, kind.decode(), namespace.decode("utf-8", "replace"), ok,
                     bool(flags & 0x01), bool(flags & 0x04))


# --- git: read commits only -------------------------------------------------------------

class Repo:
    def __init__(self, folder: Path):
        # Ignore GIT_* from the environment and `git replace` refs, which can both make git
        # show something other than what was committed.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env["GIT_NO_REPLACE_OBJECTS"] = "1"
        self.blobs: dict[str, bytes] = {}
        self.folder = folder
        self.folder = Path(self.text("rev-parse", "--show-toplevel"))

    def raw(self, *args: str) -> bytes:
        try:
            p = subprocess.run(["git", *args], cwd=self.folder, env=self.env, capture_output=True)
        except OSError as e:
            raise CannotCheck(f"could not run git: {e}") from None
        if p.returncode:
            raise CannotCheck(f"git {args[0]} failed: {visible(p.stderr.decode(errors='replace')).strip()}")
        return p.stdout

    def text(self, *args: str) -> str:
        return self.raw(*args).decode("utf-8", "surrogateescape").strip()

    def commit(self, ref: str) -> str:
        # git prefers a tag to a branch of the same name, and pushing a tag needs no approval.
        # So a tag called origin/main could stand in for main and bring its own approvers.
        places = [f"refs/{kind}{ref}" for kind in ("", "tags/", "heads/", "remotes/")]
        found = [name for name in self.text("for-each-ref", "--format=%(refname)", *places).split("\n") if name in places]
        if len(found) > 1:
            raise CannotCheck(f"{visible(ref)} could mean {visible(' or '.join(found))}. "
                              "Delete the one that should not be there, or give the full name.")
        return self.text("rev-parse", "--verify", "--end-of-options", ref + "^{commit}")

    def tree(self, commit: str) -> dict[str, tuple[str, str]]:
        """Every path in a commit: {path: (mode, object id)}."""
        entries = {}
        for line in self.raw("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
            if line:
                meta, path = line.split(b"\t", 1)
                mode, _, oid = meta.decode().split()
                entries[path.decode("utf-8", "surrogateescape")] = (mode, oid)
        return entries

    def file(self, tree: dict, path: str) -> bytes | None:
        """A plain file's bytes, None if absent. Links and submodules are refused."""
        if path not in tree:
            return None
        mode, oid = tree[path]
        if mode not in ("100644", "100755"):
            raise Problem("tampered", f"{visible(path)} is a link, not a plain file")
        if oid not in self.blobs:
            self.blobs[oid] = self.raw("cat-file", "blob", oid)
        return self.blobs[oid]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- text a person can trust ------------------------------------------------------------

# Characters that show nothing but that Unicode files under letters, marks or symbols: fillers,
# joiners and variation selectors.
UNSEEN = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]")


def visible(text: str) -> str:
    """Show control and invisible characters instead of letting them act on the terminal."""
    return "".join(
        c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") and not UNSEEN.match(c)
        else f"<U+{ord(c):04X}>" for c in text)


def oddities(text: str) -> list[str]:
    """Things in a text that could make it read differently from what it is."""
    found = []
    hidden = sorted({c for c in text if visible(c) != c})
    if hidden:
        found.append("invisible or control characters, shown as " + " ".join(map(visible, hidden)))
    fakes = sorted({c for c in text if c.translate(LOOKALIKES) != c})
    words = sorted({w for w in re.findall(r"\w+", text)
                    if any(c in fakes for c in w) and re.search("[A-Za-z]", w)})
    if words:
        found.append("words that mix Latin letters with look-alikes: " + ", ".join(words[:5]))
    return found


def skeleton(path: str) -> str:
    """What a path looks like to a person, or on a case-insensitive disk."""
    plain = "".join(c for c in unicodedata.normalize("NFKC", path) if visible(c) == c)
    return plain.translate(LOOKALIKES).casefold()


# --- what an approval covers ------------------------------------------------------------

@dataclass
class Record:
    """The text a person signs. Every line is checked again at verify time."""

    repo: str
    change: str
    approver: str
    at: str
    previous: str
    files: dict[str, str]
    also: dict[str, str] = field(default_factory=dict)

    def render(self) -> bytes:
        lines = ["SDLC approval, version 1", f"repo: {self.repo}", f"change: {self.change}",
                 f"approver: {self.approver}", f"approved-at: {self.at}", f"previous: {self.previous}"]
        lines += [f"file: {digest} {path}" for path, digest in sorted(self.files.items())]
        lines += [f"also: {digest} {path}" for path, digest in sorted(self.also.items())]
        return ("\n".join(lines) + "\n").encode()

    @classmethod
    def parse(cls, data: bytes) -> Record:
        try:
            lines = data.decode("ascii").split("\n")
            values = dict(line.split(": ", 1) for line in lines[1:6])
            files, also = {}, {}
            for line in lines[6:-1]:
                kind, digest, path = line.split(" ", 2)
                {"file:": files, "also:": also}[kind][path] = digest
            record = cls(values["repo"], values["change"], values["approver"],
                         values["approved-at"], values["previous"], files, also)
            datetime.strptime(record.at, "%Y-%m-%dT%H:%M:%SZ")
        except (ValueError, KeyError, IndexError):
            raise Problem("tampered", f"{RECORD} is not a valid approval record") from None
        if record.render() != data:  # one way to write a record, so no hidden differences
            raise Problem("tampered", f"{RECORD} is not in the exact form that `sign` writes")
        return record


class View:
    """A pull request: `head` compared with the trusted `base`."""

    def __init__(self, repo: Repo, base: str, head: str):
        self.repo = repo
        if repo.text("rev-parse", "--is-shallow-repository") != "false":
            raise CannotCheck("this is a shallow clone. Fetch the full history (fetch-depth: 0).")
        self.base_id, self.head_id = repo.commit(base), repo.commit(head)
        merge_bases = repo.raw("merge-base", "--all", self.base_id, self.head_id).split()
        if len(merge_bases) != 1:
            raise CannotCheck("base and head have more than one merge base. Merge main into the branch first.")
        self.base, self.head = repo.tree(self.base_id), repo.tree(self.head_id)
        self.fork = repo.tree(merge_bases[0].decode())
        self.changed = sorted(p for p in self.fork.keys() | self.head.keys()
                              if self.fork.get(p) != self.head.get(p))
        # Ties an approval to this repo: the first commit on main.
        self.repo_id = repo.text("rev-list", "--first-parent", "--max-parents=0", self.base_id)
        self.signers, self.soft_ok = self._signers()
        self.withdrawn = self._withdrawn()

    def _withdrawn(self) -> set[str]:
        """Approvals a person took back, from base. A line that can't be read stops everything,
        or a typing mistake would quietly leave an approval standing."""
        try:
            data = self.repo.file(self.base, WITHDRAWN)
        except Problem as e:
            raise CannotCheck(f"on main, {e}") from None
        found = set()
        for number, line in enumerate((data or b"").decode("utf-8", "replace").split("\n"), 1):
            line = line.strip(" \t\r")
            if line and not line.startswith("#"):
                if not (m := re.match(r"([0-9a-f]{64})(?: |$)", line)):
                    raise CannotCheck(f"line {number} of {WITHDRAWN} on main is not a sha256")
                found.add(m.group(1))
        return found

    def _signers(self) -> tuple[dict[bytes, dict], bool]:
        """Who may approve, from base. Lines this script does not fully understand don't count."""
        try:
            data = self.repo.file(self.base, SIGNERS)
        except Problem as e:
            raise CannotCheck(f"on main, {e}") from None
        signers, soft_ok = {}, False
        for line in (data or b"").decode("utf-8", "replace").split("\n"):
            # Only a real line break ends a line, as in ssh-keygen. splitlines() also breaks at
            # characters that a person reading the file does not see, inside a comment for example.
            line = line.strip(" \t\r")
            soft_ok = soft_ok or line == SOFT_KEYS_OK
            m = re.fullmatch(r"([a-z0-9][a-z0-9._@-]*)(?: (\S+))? ((?:sk-)?(?:ssh|ecdsa)-\S+) ([A-Za-z0-9+/=]+)(?: .*)?", line)
            if not m:
                continue
            name, options, key_type, key = m.groups()
            limits = {}
            for option in (options or "").split(","):
                o = re.fullmatch(r'(namespaces|valid-after|valid-before)="([^"]*)"|(touch-required|verify-required)|', option)
                if o is None:
                    break
                if option:
                    limits[o.group(1) or o.group(3)] = o.group(2)
            else:
                try:
                    blob = base64.b64decode(key, validate=True)
                    if Reader(blob).string().decode() == key_type and blob not in signers:
                        signers[blob] = {"name": name, **limits}
                except (ValueError, binascii.Error):
                    pass
        return signers, soft_ok

    def covered(self, change: str) -> dict[str, str]:
        """{path: sha256} of the files an approval of `change` covers."""
        paths = [f"{CHANGES}{change}/intent.md", f"{CHANGES}{change}/spec.md"]
        tests = [p for p in self.head if p.startswith(f"{TESTS}{change}/")]
        for path in paths:
            if path not in self.head:
                raise Problem("missing", f"{path} does not exist")
        # On a disk that ignores case, SPEC.md takes the place of the spec.md that was signed.
        signed = {skeleton(f"{CHANGES}{change}/{n}"): n for n in ("intent.md", "spec.md", RECORD, SIGNATURE)}
        for path in self.head:
            real = signed.get(skeleton(path))
            if real and path != f"{CHANGES}{change}/{real}":
                raise Problem("tampered", f"{visible(path)} looks like {real} but is another file")
        if not tests:
            raise Problem("missing", f"{TESTS}{change}/ has no acceptance tests")
        for path in tests:
            if not re.fullmatch(r"[!-~]+", path):
                raise Problem("tampered", f"the file name {visible(path)} has characters that can mislead. Use plain ones.")
        if len({p.casefold() for p in tests}) != len(tests):
            raise Problem("tampered", "two acceptance test files differ only in upper and lower case")
        return {p: sha(self.repo.file(self.head, p)) for p in paths + tests}

    def protected_edits(self) -> dict[str, str]:
        """Rule files this pull request changes, and approved changes it deletes."""
        gone = tuple(prefix for change in self.touched() if self.deleted(change)
                     and self.approved_on_base(change)
                     for prefix in (f"{CHANGES}{change}/", f"{TESTS}{change}/"))
        edits = {}
        for path in self.changed:
            looks_like = skeleton(path)
            # "/" added so that a link called .claude is caught too, not only files inside it.
            if (looks_like in PROTECTED_FILES or (looks_like + "/").startswith(PROTECTED_DIRS)
                    or any(f"/{d}" in f"/{looks_like}/" for d in PROTECTED_DIRS_ANYWHERE)
                    or looks_like.rsplit("/", 1)[-1] in PROTECTED_ANYWHERE or path.startswith(gone)
                    or (looks_like.startswith(TESTS) and looks_like.count("/") == 2)):  # shared conftest.py
                if not re.fullmatch(r"[!-~]+", path):
                    raise Problem("tampered", f"{visible(path)} looks like a rule file but is not one")
                data = self.repo.file(self.head, path)
                edits[path] = "deleted" if data is None else sha(data)
        return edits

    def touched(self) -> list[str]:
        """Changes this pull request adds, edits or deletes."""
        names = set()
        for path in self.changed:
            looks_like = skeleton(path)
            # git lists a link or a submodule as one path, so its content would never be looked at.
            if (path in self.head and self.head[path][0] in ("120000", "160000")
                    and (looks_like in ("changes", "tests", "tests/acceptance")
                         or re.fullmatch(r"(changes|tests/acceptance)/[^/]+", looks_like))):
                raise Problem("tampered", f"{visible(path)} is a link or a submodule where a plain folder belongs")
            for prefix in (CHANGES, TESTS):
                if looks_like.startswith(prefix) and "/" in looks_like[len(prefix):]:
                    name = path[len(prefix):].split("/")[0]
                    if not path.startswith(prefix) or not CHANGE_RE.fullmatch(name):
                        raise Problem("tampered", f"{visible(path)} looks like a change folder but is not "
                                      "named like one (changes/0001-short-name/, plain lower-case letters)")
                    names.add(name)
        return sorted(names)

    def deleted(self, change: str) -> bool:
        return not any(p.startswith((f"{CHANGES}{change}/", f"{TESTS}{change}/")) for p in self.head)

    def approved_on_base(self, change: str) -> bool:
        spec = self.repo.file(self.base, f"{CHANGES}{change}/spec.md")
        return f"{CHANGES}{change}/{RECORD}" in self.base or status(spec) in APPROVED

    def previous(self, change: str) -> str:
        """The approval already on main that a new one replaces."""
        data = self.repo.file(self.base, f"{CHANGES}{change}/{RECORD}")
        return "none" if data is None else sha(data)


def status(data: bytes | None) -> str:
    m = STATUS_RE.search((data or b"").decode("utf-8", "replace"))
    return m.group(1).lower() if m else "missing"


# --- verify -----------------------------------------------------------------------------

@dataclass
class Verdict:
    change: str
    ok: bool
    # approved, or why not: missing (no approval), stale (real, but for other text),
    # forged (not signed by someone on main), tampered (files that are not what they seem)
    kind: str
    message: str
    approver: str = ""
    at: str = ""
    proof: str = ""


def check_signature(view: View, data: bytes, armored: bytes) -> tuple[Record, str]:
    """The record and how it was signed, if someone listed on main signed it."""
    if max(len(data), len(armored)) > MAX_SIZE:
        raise Problem("tampered", f"{RECORD} is far too big to be an approval")
    record = Record.parse(data)
    try:
        sig = read_signature(armored, data)
    except ValueError as e:
        raise Problem("forged", f"{SIGNATURE} can't be read: {e}") from None
    signer = view.signers.get(sig.key)
    if signer is None:
        raise Problem("forged", f"it is signed with a key that is not in {SIGNERS} on main. "
                      "Keys added in the pull request itself don't count.")
    if not sig.valid:
        raise Problem("forged", f"{RECORD} was edited after it was signed, or the signature belongs to other text")
    if sig.namespace != NAMESPACE or signer.get("namespaces", NAMESPACE) != NAMESPACE:
        raise Problem("forged", f"the signature was made for \"{visible(sig.namespace)}\", not for an approval")
    if signer["name"] != record.approver:
        raise Problem("forged", f"it says {record.approver} approved, but {signer['name']}'s key signed it")
    now = datetime.now(timezone.utc)
    if datetime.strptime(record.at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) > now + timedelta(days=1):
        raise Problem("tampered", f"it is dated in the future ({record.at})")
    for option, wrong in (("valid-after", "is not valid yet"), ("valid-before", "has expired")):
        if option in signer:
            digits = signer[option].rstrip("Z").ljust(14, "0")
            try:
                limit = datetime.strptime(digits, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            except ValueError:
                raise Problem("forged", f"{signer['name']}'s {option} date on main can't be read") from None
            if (now < limit) == (option == "valid-after"):
                raise Problem("forged", f"{signer['name']}'s key {wrong}")
    if sig.key_type.startswith("sk-"):
        if not sig.touched:
            raise Problem("forged", "the hardware key was not touched, so nobody had to be there")
        if "verify-required" in signer and not sig.verified:
            raise Problem("forged", "the hardware key did not check a PIN or fingerprint, and main asks for that")
        return record, ("hardware key, touched, PIN or fingerprint checked" if sig.verified
                        else "hardware key, touched")
    if not view.soft_ok or "touch-required" in signer or "verify-required" in signer:
        raise Problem("forged", "it is signed with an ordinary key. That does not show a person was there, "
                      "and main accepts only hardware keys")
    return record, "ordinary key: shows the key was used, NOT that a person was there"


def approvals_in_branch(view: View, change: str) -> dict[bytes, Record]:
    """Every real approval of this change in the pull request's own commits, whatever became of it.

    This finds a newer approval that a later commit put back to an older one. It can't find one
    that was removed by rewriting the branch: git then has no trace of it, and nor does this."""
    folder, found = f"{CHANGES}{change}/", {}
    commits = view.repo.text("rev-list", "--full-history", view.head_id, f"^{view.base_id}", "--",
                             folder + RECORD, folder + SIGNATURE).split()
    for commit in [view.head_id, *commits]:
        tree = view.repo.tree(commit)
        try:
            data, armored = (view.repo.file(tree, folder + n) for n in (RECORD, SIGNATURE))
            if data is None or armored is None or data in found or sha(data) in view.withdrawn:
                continue
            record, _ = check_signature(view, data, armored)
        except Problem:
            continue  # not a real approval, so it says nothing about the real ones
        if (record.repo, record.change) == (view.repo_id, change):
            found[data] = record
    return found


def next_time(view: View, change: str) -> str:
    """The time for a new approval: now, or just after the newest one here if this clock is behind."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    for record in approvals_in_branch(view, change).values():
        now = max(now, datetime.strptime(record.at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) + timedelta(seconds=1))
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def check_newest(view: View, data: bytes, record: Record) -> int:
    """Refuse an approval when the branch itself shows a later one. Returns how many it shows.

    The times are inside the signatures, so only an approver's own computer can have set them."""
    seen = approvals_in_branch(view, record.change)
    others = [r for d, r in seen.items() if d != data]
    if newer := max((r for r in others if r.at > record.at), key=lambda r: r.at, default=None):
        raise Problem("stale", f"{record.approver} approved this on {when(record)}, but {newer.approver} approved this change "
                      f"again on {when(newer)}. An older approval can't be brought back.")
    if any(r.at == record.at for r in others):
        raise Problem("stale", "this branch holds two approvals signed at the same moment, so nobody can tell which is newer. Sign again.")
    return len(others) + 1


def when(record: Record) -> str:
    return f"{record.at[:10]} at {record.at[11:19]} UTC"


def verify_change(view: View, change: str) -> Verdict:
    verdict = Verdict(change, False, "", "")
    try:
        if not CHANGE_RE.fullmatch(change):
            raise Problem("missing", "a change is named like 0001-short-name")
        covered = view.covered(change)
        folder = f"{CHANGES}{change}/"
        for name in ("intent.md", "spec.md"):
            found = status(view.repo.file(view.head, folder + name))
            if found not in APPROVED:
                raise Problem("missing", f"{name} says 'Status: {found}', not approved")
        data = view.repo.file(view.head, folder + RECORD)
        armored = view.repo.file(view.head, folder + SIGNATURE)
        if data is None or armored is None:
            raise Problem("missing", "the status line says approved, but there is no signed approval. "
                          "Anyone, or any agent, can type that line.")
        record, verdict.proof = check_signature(view, data, armored)
        verdict.approver, verdict.at = record.approver, record.at
        who = f"{record.approver} approved something on {record.at[:10]}, but "
        if record.repo != view.repo_id:
            raise Problem("forged", f"{who}in another repo. This approval was copied here.")
        if record.change != change:
            raise Problem("forged", f"{who}it was {record.change}. This approval was copied here.")
        if sha(data) in view.withdrawn:
            raise Problem("stale", f"{who}that approval was withdrawn on main")
        if record.files != covered:
            raise Problem("stale", f"{who}not this text: {difference(record.files, covered)}")
        seen = 1
        if data != view.repo.file(view.base, folder + RECORD):
            if record.previous != view.previous(change):
                raise Problem("stale", f"{who}main has a different approval of this change since then. "
                              "An older approval can't be brought back.")
            edits = view.protected_edits()
            if record.also != edits:
                raise Problem("stale", f"{who}was not shown these rule-file edits: {difference(record.also, edits)}")
            seen = check_newest(view, data, record)
    except Problem as e:
        verdict.kind, verdict.message = e.kind, str(e)
        return verdict
    verdict.ok, verdict.kind = True, "approved"
    verdict.message = f"{record.approver} approved exactly this text on {record.at[:10]} ({verdict.proof})"
    if seen > 1:
        verdict.message += f". It is the newest of {seen} approvals in this branch"
    return verdict


def difference(before: dict[str, str], now: dict[str, str]) -> str:
    parts = [f"{p} {'was added' if p not in before else 'was removed' if p not in now else 'changed'}"
             for p in sorted(before.keys() | now.keys()) if before.get(p) != now.get(p)]
    more = f" and {len(parts) - 4} more" if len(parts) > 4 else ""
    return ", ".join(parts[:4]) + more


def verify(view: View, change: str | None) -> list[Verdict]:
    """Verdicts for one change, or for everything the pull request touches."""
    if not view.signers:
        return [Verdict(change or "(all)", False, "missing",
                        f"nobody can approve yet: main has no usable {SIGNERS}")]
    if change:
        return [verify_change(view, change)]
    try:
        verdicts = [verify_change(view, c) for c in view.touched() if not view.deleted(c)]
        edits = view.protected_edits()
    except Problem as e:
        return [Verdict("(pull request)", False, e.kind, str(e))]
    # An approval that was already on main says nothing about this pull request's edits.
    fresh = [v for v in verdicts if v.ok and
             view.repo.file(view.head, f"{CHANGES}{v.change}/{RECORD}")
             != view.repo.file(view.base, f"{CHANGES}{v.change}/{RECORD}")]
    if edits and not fresh and all(v.ok for v in verdicts):
        verdicts.append(Verdict("(rule files)", False, "missing",
                                "no new approval covers these rule-file edits: " + difference({}, edits)
                                .replace(" was added", "")))
    return verdicts


def cmd_verify(view: View, args) -> int:
    verdicts = verify(view, args.change)
    ok = all(v.ok for v in verdicts)
    if args.json:
        print(json.dumps({"ok": ok, "verdicts": [asdict(v) for v in verdicts]}, indent=2))
        return 0 if ok else 1
    for v in verdicts:
        print(f"{'PASS' if v.ok else 'FAIL'}  {v.change}  {v.kind.upper()}: {visible(v.message)}")
    if not verdicts:
        print("PASS  nothing to approve: no change folder and no rule file is touched.")
    if any(v.ok for v in verdicts):
        print(f"\nThis can't show an approval that was taken out of the branch by rewriting it. To make sure that an\n"
              f"older approval can't come back, list it in {WITHDRAWN} on main.")
    print(f"\nWho may approve was read from main ({view.base_id[:10]}), not from the pull request ({view.head_id[:10]}).")
    return 0 if ok else 1


# --- request and sign -------------------------------------------------------------------

def last_approved(view: View, change: str) -> tuple[Record | None, dict[str, bytes], str]:
    """The last real approval, and the files it covered, found by hash in the history.

    An old record counts only if its signature checks out. Otherwise an agent could plant a
    fake "last approval" of a bad spec, so that the diff looks harmless.
    """
    folder, note = f"{CHANGES}{change}/", ""
    for tree in (view.head, view.base):
        try:
            data, armored = (view.repo.file(tree, folder + n) for n in (RECORD, SIGNATURE))
            if data is None or armored is None:
                continue
            record, _ = check_signature(view, data, armored)
            if (record.repo, record.change) != (view.repo_id, change):
                raise Problem("forged", "it belongs to something else")
        except Problem as e:
            note = f"There is an approval file here, but it is not real: {e}. Everything is shown in full."
            continue
        wanted, found = dict(record.files), {}
        for commit in view.repo.text("rev-list", view.head_id, view.base_id, "--", folder,
                                     f"{TESTS}{change}/").split():
            old = view.repo.tree(commit)
            for path in [p for p in wanted if p in old and old[p][0].startswith("100")]:
                text = view.repo.file(old, path)
                if sha(text) == wanted[path]:
                    found[path] = text
                    del wanted[path]
            if not wanted:
                break
        return record, found, ""
    return None, {}, note


def body(data: bytes) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return f"    [not text: {len(data)} bytes, can't be shown. Don't approve what you can't read.]"
    return "\n".join("    " + line for line in visible(text).split("\n"))


def describe(view: View, change: str) -> tuple[dict[str, str], dict[str, str]]:
    """Print, in plain words, exactly what an approval would cover."""
    covered, edits = view.covered(change), view.protected_edits()
    old, old_text, note = last_approved(view, change)
    spec = view.repo.file(view.head, f"{CHANGES}{change}/spec.md").decode("utf-8", "replace")
    intent = view.repo.file(view.head, f"{CHANGES}{change}/intent.md").decode("utf-8", "replace")
    risk = re.search(r"^\s*\**risk\**\s*:\**\s*([a-z-]+)", spec, re.I | re.M)
    owner = re.search(r"^\**owner \(human\):\**\s*(@[A-Za-z0-9-]+)", intent, re.I | re.M)

    print(f"You are asked to approve change {change}")
    print(f"  commit {view.head_id[:12]}, compared with main at {view.base_id[:12]}")
    print(f"  owner in the intent: {owner.group(1) if owner else 'nobody named'}")
    print(f"  risk in the spec: {risk.group(1).lower() if risk else 'not stated'}")
    if risk and risk.group(1).lower() == "higher":
        print("  Higher risk needs a tech lead or a second human. This tool does not check that you are one.")
    print("\nSigning says: I read these files, and this is what should be built.")
    print("It does not say the code is right. The code is reviewed later.")
    if note:
        print(f"\nCAREFUL: {note}")
    elif old:
        print(f"\nLast approved by {old.approver} on {old.at[:10]}. Only what changed since then is shown in full.")
    else:
        print("\nNobody has approved this change before, so everything is shown in full.")

    warnings = []
    for path, digest in covered.items():
        data = view.repo.file(view.head, path)
        warnings += [f"{path} has {o}" for o in oddities(data.decode("utf-8", "replace"))]
        if old and old.files.get(path) == digest:
            print(f"\n== {path}: the same as last time")
            continue
        if old and path in old_text:
            print(f"\n== {path}: CHANGED since last time ( - before, + now )")
            before, now = (visible(d.decode("utf-8", "replace")).split("\n") for d in (old_text[path], data))
            print("\n".join("    " + line for line in list(difflib.unified_diff(before, now, lineterm="", n=2))[2:]))
            continue
        print(f"\n== {path}: {'new' if not old or path not in old.files else 'changed; the old text was not found'}")
        print(body(data))
    for path in sorted(set(old.files if old else ()) - covered.keys()):
        print(f"\n== {path}: REMOVED since last time")

    if edits:
        print("\n" + "!" * 78)
        print("This pull request ALSO changes files that decide who can approve, or what agents may do.")
        for path, digest in edits.items():
            print(f"\n== {path}{': DELETED' if digest == 'deleted' else ''}")
            if digest == "deleted":
                continue
            data = view.repo.file(view.head, path)
            warnings += [f"{path} has {o}" for o in oddities(data.decode("utf-8", "replace"))]
            try:
                before = view.repo.file(view.fork, path) or b""
            except Problem:
                before = b""
            lines = (visible(d.decode("utf-8", "replace")).split("\n") for d in (before, data))
            print("\n".join("    " + line for line in list(difflib.unified_diff(*lines, lineterm="", n=2))[2:]))
        print("!" * 78)
    ours = {f"{CHANGES}{change}/{name}" for name in (RECORD, SIGNATURE)}
    rest = [visible(p) for p in view.changed if p not in covered and p not in edits and p not in ours]
    if rest:
        print(f"\nNOT covered by your signature, though this branch changes {len(rest)} such file(s): "
              + ", ".join(rest[:6]) + (", ..." if len(rest) > 6 else ""))
    if warnings:
        print("\nLOOK TWICE")
        print("\n".join(f"  - {w}" for w in warnings))
    return covered, edits


def cmd_request(view: View, args) -> int:
    describe(view, args.change)
    print(f"\nNothing was signed. To approve, the person runs: approval.py sign {args.change} --as NAME --key FILE")
    return 0


def key_kind(path: Path) -> str:
    """hardware, passphrase or open (no passphrase), read from an OpenSSH private key file."""
    text = path.read_bytes()
    m = re.search(rb"-----BEGIN OPENSSH PRIVATE KEY-----(.+)-----END", text, re.S)
    if not m:
        raise ValueError("not an OpenSSH private key file")
    r = Reader(base64.b64decode(b"".join(m.group(1).split())))
    if r.take(15) != b"openssh-key-v1\0":
        raise ValueError("not an OpenSSH private key file")
    cipher = r.string()
    r.string(), r.string(), r.u32()
    if Reader(r.string()).string().startswith(b"sk-"):
        return "hardware"
    return "open" if cipher == b"none" else "passphrase"


def write_new(path: Path, data: bytes) -> None:
    """Write a file without following a link that somebody left in its place."""
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def cmd_sign(view: View, args) -> int:
    change, folder = args.change, view.repo.folder / "changes" / args.change
    try:
        kind = key_kind(args.key)
    except (OSError, ValueError, binascii.Error) as e:
        print(f"Can't use {args.key}: {e}")
        return 1
    if kind == "open":
        print("This key has no passphrase, so any program on this machine can sign with it.\n"
              "It proves nothing about you. Use a hardware key, or add a passphrase (ssh-keygen -p).")
        return 1
    if kind == "passphrase" and not view.soft_ok:
        print("Main accepts only hardware keys, and this is an ordinary one.")
        return 1
    if folder.resolve() != view.repo.folder.resolve() / "changes" / change or not folder.is_dir():
        print(f"changes/{change}/ is not a plain folder in this checkout. Check out the branch first.")
        return 1
    covered, edits = describe(view, change)
    for name in ("intent.md", "spec.md"):
        found = status(view.repo.file(view.head, f"{CHANGES}{change}/{name}"))
        if found not in APPROVED:
            print(f"\n{name} says 'Status: {found}'. Set it to approved and commit that first.\nNothing was signed.")
            return 1
    print(f"\nTo approve as {args.approver}, type the change's full name. Anything else stops.")
    if sys.stdin.readline().strip() != change:
        print("Nothing was signed.")
        return 1

    record = Record(view.repo_id, change, args.approver,
                    next_time(view, change),
                    view.previous(change), covered, edits)
    # No ssh-agent: an agent that is already unlocked would sign without asking the person.
    env = {k: v for k, v in os.environ.items() if k != "SSH_AUTH_SOCK"}
    with tempfile.TemporaryDirectory() as tmp:
        text = Path(tmp) / RECORD
        text.write_bytes(record.render())
        try:
            code = subprocess.call(["ssh-keygen", "-Y", "sign", "-f", str(args.key), "-n", NAMESPACE, str(text)], env=env)
        except OSError:
            print("ssh-keygen was not found. It comes with OpenSSH, which git usually brings along.")
            return 1
        made = Path(tmp) / SIGNATURE
        if code or not made.is_file():
            print("ssh-keygen did not sign. Nothing was written.")
            return 1
        armored = made.read_bytes()
    try:
        check_signature(view, record.render(), armored)
    except Problem as e:
        print(f"The signature would not count: {e}. Nothing was written.")
        return 1
    write_new(folder / RECORD, record.render())
    write_new(folder / SIGNATURE, armored)
    print(f"Signed. Commit changes/{change}/{RECORD} and {SIGNATURE}, then push.")
    if older := approvals_in_branch(view, change):
        print(f"\nThis replaces {len(older)} earlier approval{'s' if len(older) > 1 else ''} in this branch. Whoever can rewrite the branch can "
              f"bring\nan earlier one back, and then it counts again. To rule that out, add to {WITHDRAWN} on main:\n")
        print("\n".join(f"{sha(data)}  {change}, {r.approver}, {r.at}" for data, r in older.items()))
    return 0


# --- command line -----------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run in (("request", cmd_request), ("sign", cmd_sign), ("verify", cmd_verify)):
        p = commands.add_parser(name)
        p.set_defaults(run=run)
        p.add_argument("change", nargs="?" if name == "verify" else None)
        p.add_argument("--base", default="origin/main", help="the protected branch")
        p.add_argument("--head", default="HEAD")
        p.add_argument("--repo", type=Path, default=Path("."))
        if name == "verify":
            p.add_argument("--json", action="store_true")
        if name == "sign":
            p.add_argument("--as", dest="approver", required=True, help=f"your name in {SIGNERS}")
            p.add_argument("--key", type=Path, required=True, help="your private key file")
    args = parser.parse_args(argv)
    try:
        view = View(Repo(args.repo), args.base, args.head)
        if args.command != "verify" and not CHANGE_RE.fullmatch(args.change):
            raise Problem("missing", "a change is named like 0001-short-name")
        return args.run(view, args)
    except Problem as e:
        print(f"Stopped: {visible(str(e))}")
        return 1
    except CannotCheck as e:
        print(f"Can't check: {visible(str(e))}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
