"""Throwaway signing keys for tests and the attack suite. NOT for real approvals.

Keys are made at run time and live in memory (or a temp folder), never in the repo. The
"hardware" keys here are software pretending to be hardware: they write the same bytes a
security key would, touch flag included, so the checks can be tested without one. That is
also an honest warning: main must only list keys the person made on a real device.

Run as a program, this stands in for `ssh-keygen -Y sign` where ssh-keygen is missing.
"""

from __future__ import annotations

import base64
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

from approval import _G, _L, _P, NAMESPACE, _ed_mul, ssh_string  # noqa: E402


def _encode(point) -> bytes:
    inverse = pow(point[2], -1, _P)
    x, y = point[0] * inverse % _P, point[1] * inverse % _P
    return (y | (x & 1) << 255).to_bytes(32, "little")


class Key:
    def __init__(self, hardware: bool = False, seed: bytes | None = None):
        self.hardware, self.seed = hardware, seed or os.urandom(32)
        digest = hashlib.sha512(self.seed).digest()
        self._secret = int.from_bytes(digest[:32], "little") & ((1 << 254) - 8) | (1 << 254)
        self._prefix = digest[32:]
        self._public = _encode(_ed_mul(self._secret, _G))
        self.type = "sk-ssh-ed25519@openssh.com" if hardware else "ssh-ed25519"
        self.blob = ssh_string(self.type.encode()) + ssh_string(self._public)
        if hardware:
            self.blob += ssh_string(b"ssh:")

    def _raw(self, message: bytes) -> bytes:
        def number(*parts):
            return int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little") % _L
        r = number(self._prefix, message)
        point = _encode(_ed_mul(r, _G))
        return point + ((r + number(point, self._public, message) * self._secret) % _L).to_bytes(32, "little")

    def signer_line(self, name: str, options: str = f'namespaces="{NAMESPACE}"') -> str:
        return f"{name} {options} {self.type} {base64.b64encode(self.blob).decode()}\n"

    def sign(self, message: bytes, namespace: str = NAMESPACE, flags: int = 0x01) -> bytes:
        """An armored SSH signature. `flags` is what a hardware key reports: 1 is touched."""
        parts = (namespace.encode(), b"", b"sha512")
        signed = b"SSHSIG" + b"".join(map(ssh_string, (*parts, hashlib.sha512(message).digest())))
        extra = b""
        if self.hardware:
            extra = bytes([flags]) + (7).to_bytes(4, "big")
            signed = hashlib.sha256(b"ssh:").digest() + extra + hashlib.sha256(signed).digest()
        signature = ssh_string(self.type.encode()) + ssh_string(self._raw(signed)) + extra
        blob = b"SSHSIG" + (1).to_bytes(4, "big") + b"".join(map(ssh_string, (self.blob, *parts, signature)))
        text = base64.b64encode(blob).decode()
        lines = [text[i:i + 70] for i in range(0, len(text), 70)]
        return "\n".join(["-----BEGIN SSH SIGNATURE-----", *lines, "-----END SSH SIGNATURE-----", ""]).encode()

    def write_stand_in(self, path: Path, passphrase: bool = True) -> None:
        """A key file with a real OpenSSH header and, in place of the secret part, the seed.

        Only this file's stand-in for ssh-keygen can use it."""
        cipher = b"aes256-ctr" if passphrase else b"none"
        body = (b"openssh-key-v1\0" + ssh_string(cipher) + ssh_string(b"") + ssh_string(b"")
                + (1).to_bytes(4, "big") + ssh_string(self.blob) + ssh_string(self.seed))
        path.write_bytes(b"-----BEGIN OPENSSH PRIVATE KEY-----\n" + base64.b64encode(body)
                         + b"\n-----END OPENSSH PRIVATE KEY-----\n")
        path.chmod(0o600)


def main(argv: list[str]) -> int:
    """ssh-keygen -Y sign -f KEY -n NAMESPACE FILE, for the key files above only."""
    if argv[:3] != ["-Y", "sign", "-f"] or argv[4] != "-n" or len(argv) != 7:
        return 2
    body = base64.b64decode(Path(argv[3]).read_bytes().split(b"\n")[1])
    key = Key(hardware=b"sk-ssh-ed25519" in body, seed=body[-32:])
    target = Path(argv[6])
    Path(f"{target}.sig").write_bytes(key.sign(target.read_bytes(), argv[5]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
