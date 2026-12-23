#!/usr/bin/env python3
"""Turn a production incident into a draft intent. Standard library only (Python 3.11+).

    python scripts/incident.py from <file>       draft a change from a log, trace, alert or issue
    python scripts/incident.py try <change>      run the drafted regression test in a throwaway copy
    python scripts/incident.py links [<change>]  which changes led to incidents
    python scripts/incident.py view --out <file> one page: change, merge, incident, next intent

Options for `from`: --days N (how far back to look, 14 by default), --dry-run (write nothing),
--json (print the result as JSON).

What to rely on:

- Everything it writes is a draft. A person confirms the intent. It never sets a status, and it
  never edits an existing change folder except to add a repeat incident to one it made itself.
- The incident is data. Its text is masked (secrets, personal details), quoted with line
  numbers, and never used as a path, a command or a status. Folder names come from the repo's
  own function names or from a hash.
- `from` runs git and nothing else. Only `try`, which a person starts, runs the repo's code.
- The likely cause is a guess with reasons. When the reasons are weak it says "can't tell".
"""

from __future__ import annotations

import ast
import builtins
import contextlib
import difflib
import hashlib
import html
import io
import json
import keyword
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate  # noqa: E402

ROOT = gate.ROOT
RECORD = "incident.json"
EVIDENCE = "evidence.md"
MAX_BYTES = 5_000_000
MAX_LINE = 2_000
MAX_STRING = 8_000  # the same, for one string inside JSON
SPARE = 400  # read a little further than MAX_LINE, so that a secret at the cut is still whole
MAX_COMMITS = 400
UNSURE = "can't tell"

# How much each reason counts. A commit is named only with a direct reason, enough points and a
# clear lead over the next one. tests/sdlc/incident_samples.py scores the result.
POINTS = {
    "failing line": 6, "outer line": 3, "before failing line": 4, "outer function": 2,
    "called on failing line": 4, "called earlier": 3,
    "nearby": 1, "removed name": 5, "added name": 3, "file in trace": 1, "within a day": 2, "within three days": 1,
}
DIRECT = {"failing line", "outer line", "before failing line", "called on failing line",
          "called earlier", "removed name", "added name"}
# When the network, the disk or a certificate fails, editing the line that noticed it proves
# nothing. Only a name from the error in the diff does (a changed address or time limit).
DIRECT_OUTSIDE = {"removed name", "added name"}
NAMES = {"removed name", "added name"}
ENOUGH, SURE = 5, 8
LEAD, SURE_LEAD = 2, 3


# --- masking ----------------------------------------------------------------------------

def luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def jumps(text: str) -> float:
    """How often the kind of letter changes: small, capital, digit. Random text does it at more
    than half of its letters, and names such as PaymentServiceFactory at about a quarter."""
    kinds = [0 if c.islower() else 1 if c.isupper() else 2 if c.isdigit() else 3 for c in text]
    return sum(a != b for a, b in zip(kinds, kinds[1:])) / max(len(text) - 1, 1)


def drawn(text: str) -> bool:
    """Does this look drawn at random? Long hex counts, though a commit or a trace id does as well,
    so only ask next to a word such as key."""
    core = text.strip("=")
    if re.fullmatch(r"[0-9a-f]{20,}|[0-9A-F]{20,}", core):
        return True
    return len(core) >= 12 and any(c.isdigit() for c in core) and jumps(core) >= 0.4


# Letters with digits that are no secret: a time, a size, a version, a path, a file, a reference.
PLAIN = re.compile(r"\d+(?:\.\d+)?(?:ms|s|m|h|d|kb|mb|gb|st|nd|rd|th|x|k)+|(?:\d+[a-z]+){2,3}|v?\d+(?:\.\d+)+\S*|\d{4}-\d\d-\d\d\S*|"
                   r"(?-i:[A-Z]{2,6}-\d+|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)|[\w.-]+=\S*|[a-z][a-z0-9.]*/\S*|/\S*|\S*://\S*|\S*\.[a-z]{1,5}|\S+\(\)?|"
                   r"[0-9a-f]{8}-[0-9a-f]{4}-\S*|\S*\[masked\S*|(?:utf|sha|md|http|oauth|base|ipv|p)-?\d+", re.I)


def made_up(text: str) -> bool:
    """Next to the word password or token: letters and digits together, as in Winter-Lamp42."""
    return len(text) >= 6 and any(c.isdigit() for c in text) and any(c.isalpha() for c in text) and not PLAIN.fullmatch(text)


class Masker:
    """Replaces secrets and personal details. The same value always gets the same number."""

    SECRET_KEYS = (r"(?:[a-z0-9]{1,20})?pass(?:words?|wd|phrase|code)|pass|pwd|pw|secrets?|tokens?|api[_-]?keys?|access[_-]?keys?|auth|"
                   r"(?:secret|signing|encryption|master|account|shared|license|hmac)[_-]?keys?(?:[_-]?base)?|"
                   r"authorization|bearer|credentials?|private[_-]?keys?|session(?:[_-]?id)?|cookie|signature|sig|otp|pin|cvv|senha")
    # The same endings in accessToken, dbPassword and AccountKey, where no _ or - marks the last word.
    SECRET_CAMEL = (r"Pass(?:word|wd|phrase)?|Pwd|Secret|Token|(?:Api|API|Access|Secret|Signing|Encryption|Master|Account|"
                    r"Shared|Private)Key|Auth|Authorization|Credentials?|Session(?:I[dD])?|Cookie|Signature|O(?:tp|TP)|P(?:in|IN)|C(?:vv|VV)")
    PERSON_CAMEL = (r"Email|EmailAddress|(?:Phone|Mobile|Cell|I[dD]|Account)Number|Phone|Mobile|(?:First|Last|Full|User|"
                    r"Customer|Contact)Name|Surname|Address|Street|Passport|S(?:sn|SN)|DateOfBirth|D(?:ob|OB)|I(?:ban|BAN)")
    PERSON_KEYS = (r"e?mail|(?:phone|mobile|cell)(?:[_ -]?number)?|msisdn|first[_ -]?name|last[_ -]?name|full[_ -]?name|surname|"
                   r"user[_ -]?name|customer[_ -]?name|contact[_ -]?name|address|street|id[_ -]?number|passport|"
                   r"ssn|date[_ -]?of[_ -]?birth|dob|account[_ -]?number|iban")
    TOKENS = re.compile(
        r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_\w{20,}|\bglpat-[\w-]{16,}"
        r"|\bsk-[A-Za-z0-9_-]{16,}|\b[srp]k_(?:live|test)_[A-Za-z0-9]{10,}|\bxox[abeoprs]-[A-Za-z0-9-]{10,}"
        r"|\bAIza[\w-]{30,}|\bya29\.[\w-]{20,}|\bGOCSPX-[\w-]{20,}|\bdo[opr]_v1_[0-9a-f]{40,}|\bhf_[A-Za-z0-9]{20,}|\bshp(?:at|ca|pa|ss)_[0-9a-fA-F]{20,}"
        r"|\bSK[0-9a-f]{32}\b|\bdapi[0-9a-f]{32}\b|\bglsa_\w{20,}|\bpypi-[\w-]{30,}|\bxapp-[\w-]{20,}|\bAGE-SECRET-KEY-1[A-Z0-9]{30,}"
        r"|\b\d{8,10}:AA[\w-]{30,}|(?<![\w~.-])[\w.~-]{3}\dQ~[\w.~-]{30,}|(?<![\w-])(?=[A-Z-]*\d)[A-Z0-9]{4,8}(?:-[A-Z0-9]{4,8}){3,}(?![\w-])"
        r"\bwhsec_[A-Za-z0-9]{10,}|\bnpm_[A-Za-z0-9]{20,}|\bSG\.[\w-]{10,}\.[\w-]{10,}|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*")
    BEARER = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9+/=._~-]{8,}", re.I)
    URL_LOGIN = re.compile(r"(\b[a-z][a-z0-9+.-]{1,20}:(?:\\?/){2})[^\s/@:]{0,200}:[^\s/]{1,200}@", re.I)
    # key=value, key: value, "key": "value" and "key": 123, with any prefix on the key (db_password).
    KEYED = (r"""((?<![A-Za-z0-9])(?:[A-Za-z0-9]{{1,30}}[_-]){{0,4}}(?:{keys})(\\*["']?)\s{{0,12}}(?:=>|[=:])\s{{0,12}})""")
    # A quoted value may also run to the end of the line, because logs get cut short.
    VALUE = r"""("(?:[^"\\]|\\.)*(?:"|\\?$)|'(?:[^'\\]|\\.)*(?:'|\\?$)|\\+["'](?:(?!\\+["']).)*(?:\\+["']|$)|[^\s,;&"'})\]]+)"""
    CAMEL = r"""((?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]{{0,40}}?(?:{keys})(\\*["']?)\s{{0,12}}(?:=>|[=:])\s{{0,12}})"""
    # Headers and flags whose secret is not the one word after the key.
    COOKIE = re.compile(r"""(\b(?:set-)?cookie\\*["']?\s{0,12}(?:=>|[:=,])\s{0,12}\\*["']?)"""
                        r"""([^\s;,="'\\]+=[^\s;"'\\]*(?:;\s{0,3}[^\s;="'\\]+(?:=[^\s;"'\\]*)?)*)""", re.I)
    SCHEME = re.compile(r"""(\bauthorization\\*["']?\s{0,12}(?:=>|[:=,])\s{0,12}\\*["']?)"""
                        r"""((?:token|api-?key|key|negotiate|ntlm)\s+[^\s"'\\,;]+|(?:digest|aws4-hmac-sha256|hawk|oauth)\s.*)""", re.I)
    PHRASE = re.compile(r"""(pass[_ -]?phrase\s{0,12}[=:]\s{0,12})([^\s"'\\[].*)""", re.I)
    FLAG = re.compile(r"""((?<![\w-])--(?:[a-z0-9]{1,20}-){0,3}(?:password|passwd|pwd|token|secret|key)(\b)\s{1,3})(?!-)""" + VALUE, re.I)
    EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){1,6}\b")
    CARD = re.compile(r"(?<![\w.-])\d(?:[ -]?\d){12,18}(?![\w-])")
    PHONE = re.compile(r"(?<![\w.:-])(?:\+\d{1,3}[ -]?(?:\(?\d{1,4}\)?[ -]?){1,4}\d{2,4}|0\d{2}[ -]\d{3}[ -]\d{4}|0\d{9})(?![\w-])")
    IPV4 = re.compile(r"(?<![\w.])(?!0\.0\.0\.0\b|127\.)(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w.])")
    IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-f]{1,4}:){3,7}(?::?[0-9a-f]{1,4}){1,4}(?![\w:])", re.I)
    HOME = re.compile(r"((?:/home/|/Users/|\\Users\\))([^/\\\s\"':]+)")
    LONG = re.compile(r"(?<![\w/+.-])(?=[A-Za-z0-9+/_-]*[A-Z])(?=[A-Za-z0-9+/_-]*[a-z])(?=[A-Za-z0-9+/_-]*\d)"
                      r"[A-Za-z0-9+_-]{32,}={0,2}(?![\w/])")
    # A run of letters with no key beside it, such as a bare cloud key. `drawn` decides.
    BARE = re.compile(r"(?<![\w+=.%/-])[A-Za-z0-9+/]{32,}={0,2}(?![\w+/=-])|(?<![\w+.%-])[A-Za-z0-9_-]{20,}(?![\w=-])")
    # Small and capital letters, digits and a mark such as ! or $ in one word: people write passwords like that and little else.
    MARKED = re.compile(r"""(?<![^\s"'])(?=\S*[a-z])(?=\S*[A-Z])(?=\S*\d)(?=\S*[!#$%^&*~])[\w!#$%^&*~+-]{8,40}(?![^\s"',;])""")
    PHRASES = re.compile(r"(\b(?:seed|recovery|mnemonic|backup)[ _-](?:phrase|words|codes?)\s*(?::|=|is|are|was|were)\s*)(\S.*)", re.I)
    SETTING = re.compile(r"((?<![\w])(?:[A-Z0-9]+_)+(?:PASS|PASSWORD|PWD|TOKEN|SECRET|KEY)\s+)(\S{6,})")
    # The words that announce a secret in a sentence, and what follows them.
    WORDS = (r"pass(?:words?|wd|phrases?|codes?)|pwd|pw|temp pass|tokens?|secrets?|credentials?|creds|senhas?|mot de passe|contraseña|wagwoord|logins?|"
             r"(?:api|access|secret|signing|licen[cs]e|private|encryption|storage)[ _-]?keys?(?: id)?")
    SAID = re.compile(rf"(?<![\w./-])({WORDS})(?![\w./(-])(.{{0,160}})", re.I)
    IS = re.compile(r"""(\s(?:is|was|to|should be|é|era)\s+|\s*(?:->|=>|[:=|/])\s*)(["']?)([^\s"'|,;]{4,64})(?=\2(?:[\s,;.|]|$))""", re.I)
    QUOTED = re.compile(rf"""((?<![\w./-])(?:{WORDS})\s(?:is|was|to|should be)\s+(["']))((?:(?!\2).){{3,80}})(?=\2)""", re.I)
    TRIED = re.compile(rf"\b(?:use|using|with|try|tried)\s+(?:the\s+|a\s+)?(?:{WORDS})\s+([A-Za-z]{{4,}})", re.I)
    DIGITS = re.compile(r"\b((?:pin|otp|pass ?code|(?:one[ -]?time|verification|security|access|sms|login) code)s?\b)(.{0,40})", re.I)
    CURL = re.compile(r"(\s-u\s+|\s--user\s+)([^\s:]{1,64}):(\S+)")
    SHORT = re.compile(r"(\bsshpass\s+-p\s*|\b(?:mysql|mysqldump|mysqladmin|mariadb)\b.{0,80}?\s-p)([^\s-]\S*)")
    # What people say about a password that isn't the password.
    TALK = set("required wrong missing expired invalid incorrect empty blank null none unknown weak short long stale reset revoked malformed "
               "correct valid optional visible hidden stored read sent used unset disabled enabled down slow broken gone absent "
               "still only also being just never always there here this that they them your user from with what when "
               "on off in out at over under above below near full live new old".split())
    PLURAL = re.compile(r"""(?<![A-Za-z0-9])((?:[A-Za-z0-9]{1,30}[_-]){0,4}(?:passwords|tokens|secrets|(?:api|access|private|signing)?[_ -]?keys|credentials)"""
                        r"""\\*["']?\s{0,3}(?:=>|[=:])\s{0,3})(.*)""", re.I)
    PAIR = re.compile(rf"""((?:name|key|field)\\*["']?\s*[:=]\s*\\*["']?[\w.-]{{0,60}}?(?:{SECRET_KEYS}|key)\\*["']?\s*,\s*\\*["']?value\\*["']?\s*[:=]\s*)"""
                      + VALUE, re.I)
    # Lines that say that the next lines hold secrets.
    LIST_HEAD = re.compile(rf"""(?:^|[\s"'_-])(?:{WORDS}|keys)["']?(?:\s[\w ]{{0,40}})?\s*[:=]\s*[\[({{]?\s*$|^[\s#*|-]*(?:{WORDS})[\s*:|]*$""", re.I)
    NAME_LINE = re.compile(rf"""^\s*-?\s*["']?(?:name|key|field)["']?\s*[:=]\s*["']?[\w.-]*(?:{SECRET_KEYS}|key)["']?,?\s*$""", re.I)
    ITEM = re.compile(r"""^(\s*(?:[-*\u2022]\s+|\d+[.)]\s+)?(?:["']?[\w.-]{1,40}["']?\s*[:=]\s+)?["']?)([^\s"',]+)(["']?\s*,?\s*)$""")
    NAMED = re.compile(r"\b((?:opened|reported|raised|created|submitted|logged) by:?\s+|(?:reporter|author|assignee|customer|"
                       r"contact|name)\s*:\s*)((?:@[\w-]+)|(?:[A-Z][\w'-]+(?: [A-Z][\w'-]+){0,3}))", re.I | re.A)

    def __init__(self) -> None:
        self.seen: dict[tuple[str, str], int] = {}
        self.doubts: list[int] = []  # lines where something may have got through
        self.notes: list[str] = []
        self.secret = re.compile(self.KEYED.format(keys=self.SECRET_KEYS) + self.VALUE, re.I)
        self.person = re.compile(self.KEYED.format(keys=self.PERSON_KEYS) + self.VALUE, re.I)
        self.secret_camel = re.compile(self.CAMEL.format(keys=self.SECRET_CAMEL) + self.VALUE)
        self.person_camel = re.compile(self.CAMEL.format(keys=self.PERSON_CAMEL) + self.VALUE)
        self.xml = re.compile(rf"(<(?:[\w-]{{1,30}}:)?[\w-]{{0,30}}?(?:{self.SECRET_KEYS}|{self.PERSON_KEYS})>)([^<>]{{1,400}})(?=</)", re.I)

    def tag(self, kind: str, value: str) -> str:
        numbers = [n for (k, _), n in self.seen.items() if k == kind]
        n = self.seen.setdefault((kind, value), len(numbers) + 1)
        return f"[masked {kind} {n}]"

    def keyed(self, m: re.Match, kind: str) -> str:
        value = m[3]
        # "InvalidToken: no such user" is an error and not a key, unlike InvalidToken="..." or "InvalidToken": ...
        if m[1][0].isupper() and not m[1].isupper() and not m[2] and ":" in m[1] and kind.startswith("camel"):
            return m[0]
        kind = kind.removeprefix("camel ")
        if re.search(r"tokens\W*$", m[1], re.I) and re.fullmatch(r"\d{1,7}", value):
            return m[0]  # a count, as in max_tokens: 4096
        quote = re.match(r"""\\*["']|""", value)[0]
        bare = value.strip("\\\"'")
        if not bare or bare.startswith("[masked") or bare in ("null", "None", "true", "false", "{", "[", "[{"):
            return m[0]
        # A bare number under a JSON key becomes a string, so the line stays valid JSON.
        quote = quote or ('"' if m[2] else "")
        return f"{m[1]}{quote}{self.tag(kind, bare)}{quote}"

    def digits(self, m: re.Match) -> str:
        number = re.sub(r"\D", "", m[0])
        return self.tag("number", number) if luhn(number) else m[0]

    def named(self, m: re.Match) -> str:
        """'Opened by Jo Example' and '@handle'. Only a capitalised name or a handle counts."""
        name = m[2]
        if re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+", name):
            return m[0]  # a setting and not a person
        return f"{m[1]}{self.tag('name', name)}" if name[0] == "@" or name[0].isupper() else m[0]

    def said(self, m: re.Match) -> str:
        """'the password is Winter-Lamp42' and 'use token 9f8e...': no key and no equals sign."""
        rest = self.IS.sub(self.told, m[2], count=1) if not m[2].startswith(("=", ":")) or "[masked" not in m[2] else m[2]
        rest = re.sub(r"""[^\s"',;|()\[\]{}<>]+""", lambda w: self.tag("secret", w[0]) if made_up(w[0].rstrip(".:")) else w[0], rest)
        return m[1] + rest

    def talk(self, word: str) -> bool:
        """Is this about a password, and not one? `password is required`"""
        return word.isalpha() and (word.lower() in self.TALK or re.search(r"(?:ed|ing|ble|id|ent|ant|ive|tion)$", word.lower()) is not None)

    def told(self, m: re.Match) -> str:
        word = m[3].rstrip(".!?:")
        if not word or self.talk(word) or (word.isalpha() and m[1].strip() == "to") or "masked" in word or PLAIN.fullmatch(word) or not m[1].strip(" :=|/->"[:1]) or word.isdigit():
            return m[0]
        return f"{m[1]}{m[2]}{self.tag('secret', m[3])}"

    def many(self, m: re.Match) -> str:
        """tokens = a, b, c and "passwords": ["a", "b"]"""
        inside = m[2][:1] in "[({"
        def one(w: re.Match) -> str:
            v = w[2]
            if v.isdigit() or "masked" in v or v in ("null", "None", "true", "false") or PLAIN.fullmatch(v):
                return w[0]
            return f"{w[1]}{self.tag('secret', v)}" if inside or made_up(v) or drawn(v) else w[0]
        end = re.search(r"[\])}]", m[2]) if inside else None
        cut = end.start() if end else len(m[2])
        return m[1] + re.sub(r"""(^|[\s,;"'\[({])([^\s,;"'\[\](){}]+)""", one, m[2][:cut]) + m[2][cut:]

    def line(self, text: str) -> str:
        text = self.URL_LOGIN.sub(lambda m: f"{m[1]}{self.tag('login', m[0])}@", text)
        text = self.BEARER.sub(lambda m: f"{m[1]} {self.tag('secret', m[0])}", text)
        text = self.TOKENS.sub(lambda m: self.tag("secret", m[0]), text)
        for pattern in (self.COOKIE, self.SCHEME, self.PHRASE, self.PHRASES):
            text = pattern.sub(lambda m: m[0] if m[2].startswith("[masked") else f"{m[1]}{self.tag('secret', m[2])}", text)
        text = self.FLAG.sub(lambda m: self.keyed(m, "secret"), text)
        text = self.CURL.sub(lambda m: f"{m[1]}{m[2]}:{self.tag('secret', m[3])}", text)
        text = self.SHORT.sub(lambda m: f"{m[1]}{self.tag('secret', m[2])}", text)
        text = self.PAIR.sub(lambda m: f"{m[1]}\"{self.tag('secret', m[2])}\"", text)
        text = self.PLURAL.sub(self.many, text)
        text = self.xml.sub(lambda m: f"{m[1]}{self.tag('secret', m[2])}", text)
        text = self.secret.sub(lambda m: self.keyed(m, "secret"), text)
        text = self.secret_camel.sub(lambda m: self.keyed(m, "camel secret"), text)
        text = self.EMAIL.sub(lambda m: self.tag("email", m[0].lower()), text)
        text = self.person.sub(lambda m: self.keyed(m, "detail"), text)
        text = self.person_camel.sub(lambda m: self.keyed(m, "camel detail"), text)
        text = self.NAMED.sub(self.named, text)
        text = self.CARD.sub(self.digits, text)
        text = self.PHONE.sub(lambda m: self.tag("phone", re.sub(r"\D", "", m[0])), text)
        text = self.IPV4.sub(lambda m: self.tag("address", m[0]), text)
        text = self.IPV6.sub(lambda m: self.tag("address", m[0]), text)
        text = self.HOME.sub(lambda m: f"{m[1]}{self.tag('user', m[2])}", text)
        text = self.LONG.sub(lambda m: self.tag("secret", m[0]), text)
        text = self.BARE.sub(lambda m: self.tag("secret", m[0]) if jumps(m[0]) >= 0.4 and re.search("[a-z]", m[0]) and re.search("[A-Z]", m[0])
                             and re.search(r"\d.*\d", m[0]) else m[0], text)
        text = re.sub(r"(\b\w{0,30}key\\*[\"']?\s{0,3}[:=]?\s{0,3}\\*[\"']?)([\w+/=-]{16,})",
                      lambda m: f"{m[1]}{self.tag('secret', m[2])}" if drawn(m[2]) else m[0], text, flags=re.I)
        text = self.SETTING.sub(lambda m: f"{m[1]}{self.tag('secret', m[2])}" if made_up(m[2]) or drawn(m[2]) else m[0], text)
        text = self.MARKED.sub(lambda m: self.tag("secret", m[0]), text)
        text = self.QUOTED.sub(lambda m: m[0] if "masked" in m[3] else f"{m[1]}{self.tag('secret', m[3])}", text)
        text = self.SAID.sub(self.said, text)
        return self.DIGITS.sub(lambda m: m[1] + re.sub(r"\b\d{4,8}\b", lambda n: self.tag("secret", n[0]), m[2]), text)

    def lines(self, lines: list[str]) -> list[str]:
        out, in_key, listing, pair, column = [], False, 0, False, None
        for number, text in enumerate(lines, 1):
            if re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY", text):
                in_key = True
            done = "[masked private key]" if in_key else self.line(text)
            if re.search(r"-----END [A-Z ]*PRIVATE KEY", text):
                in_key = False
            item = self.ITEM.match(done)
            if item and (listing or pair) and "[masked" not in done and not item[2].isdigit() and not PLAIN.fullmatch(item[2]):
                # Under "tokens:" every item is one. Under a looser heading it has to look like one.
                if pair and re.search(r"value", item[1], re.I) or made_up(item[2]) or drawn(item[2]):
                    done = f"{item[1]}{self.tag('secret', item[2])}{item[3]}"
            if column and done.count(column[1]) == column[2]:
                cells = done.split(column[1])
                if (cell := cells[column[0]].strip()) and "[masked" not in cell:
                    cells[column[0]] = cells[column[0]].replace(cell, self.tag("secret", cell))
                done = column[1].join(cells)
            else:
                column = self.header(text)
            listing = 20 if self.LIST_HEAD.search(text) else listing - 1 if listing and (item or not text.strip()) else 0
            pair = self.NAME_LINE.match(text) is not None
            if self.doubtful(done):
                self.doubts.append(number)
            out.append(done)
        return out

    def header(self, text: str) -> tuple[int, str, int] | None:
        """The place of a password column in a table's first line."""
        for mark in ("|", ",", ";"):
            cells = [c.strip(" \"'").lower() for c in text.split(mark)]
            if len(cells) > 2 and all(re.fullmatch(r"[a-z][a-z0-9_ ]{0,30}|", c) for c in cells):
                for i, c in enumerate(cells):
                    if re.fullmatch(self.SECRET_KEYS, c, re.I):
                        return i, mark, len(cells) - 1
        return None

    def doubtful(self, text: str) -> bool:
        """Is something left that a person should look at before this is shared?"""
        for m in self.SAID.finditer(text):
            told = self.IS.match(m[2])
            if told and "masked" not in told[0] and not told[3].isdigit() and not self.talk(told[3].rstrip(".!?:")):
                return True
        if any(not self.talk(m[1]) for m in self.TRIED.finditer(text)):
            return True
        return any(re.search("[a-z]", w) and re.search("[A-Z]", w) and re.search(r"\d", w) and re.search(r"[!#$%&*@^~_-]", w)
                   and not PLAIN.fullmatch(w) for w in re.findall(r"""(?<!\S)[^\s"',;()\[\]{}<>:/.=]{8,64}(?!\S)""", text))

    def count(self) -> int:
        return len(self.seen)


# Everything that a reader or a terminal could take for a new line, plus control and
# direction-changing characters.
BREAKS = re.compile("\r\n|[\n\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")
HIDDEN = re.compile("[\x00-\x08\x0e-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
ANSI = re.compile("\x1b\\[[0-9;?]*[A-Za-z]")


def lay_out(text: str) -> str:
    """JSON with one field to a line. The strings and numbers are copied, not rewritten. A very
    long string keeps its start and its end, because the end of a trace says what failed."""
    out, depth = [], 0
    for m in re.finditer(r'"(?:[^"\\]|\\.)*"|[\[\]{},]|[^\s"\[\]{},]+', text):
        t = m[0]
        if t in ("{", "["):
            depth += 1
            out.append(t + "\n" + " " * depth)
        elif t in ("}", "]"):
            depth = max(depth - 1, 0)
            out.append("\n" + " " * depth + t)
        elif t == ",":
            out.append(",\n" + " " * depth)
        else:
            out.append(t + " " if t == ":" else t)
    return "".join(out)


def shorten(line: str) -> str:
    """Cut a JSON string that is still too long after masking, and leave the line valid JSON."""
    if len(line) <= MAX_STRING:
        return line
    m = re.fullmatch(r'(\s*(?:"(?:[^"\\]|\\.)*"\s*:\s*)?")(.*)("\s*,?)', line)
    if not m:
        return line
    half = (MAX_STRING - len(m[1])) // 2
    head, tail = m[2][:half], m[2][-half:]
    # Cut between two lines of the string where there are any, and never inside an escape.
    if (at := head.rfind("\\n")) > 0 and (to := tail.find("\\n")) >= 0:
        return f"{m[1]}{head[:at]}\\n[cut here]{tail[to:]}{m[3]}"
    return f"{m[1]}{re.sub(r'(?:[^ ]{0,200})$', '', head)}[cut here]{m[3]}"


def read_incident(path: Path) -> tuple[list[str], Masker]:
    """The file as masked, single-line strings. Nothing else in this script sees the raw text."""
    raw = path.read_bytes()
    if len(raw) > MAX_BYTES:
        raise SystemExit(f"{path.name} is over {MAX_BYTES // 1_000_000} MB. Cut it down to the part that failed.")
    text = raw.decode("utf-8", errors="replace")
    if not text.strip():
        raise SystemExit(f"{path.name} is empty.")
    masker = Masker()
    # JSON can spell any letter as \u0061, which would walk past the masking.
    text = re.sub(r"(?<!\\)\\u00([2-7][0-9a-fA-F])",
                  lambda m: c if (c := chr(int(m[1], 16))) not in '"\\\x7f' else m[0], text)
    if text.lstrip("\ufeff \n\r\t")[:1] in ("{", "[") and max(map(len, BREAKS.split(text))) > MAX_LINE:
        with contextlib.suppress(ValueError, RecursionError):
            json.loads(text.lstrip("\ufeff"))
            masker.notes.append("The file was JSON on one very long line, so it is quoted here with one field to a line.")
            clean = [HIDDEN.sub("", ANSI.sub("", l)) for l in BREAKS.split(lay_out(text.lstrip("\ufeff")))]
            return [shorten(l) for l in masker.lines(clean)], masker
    lines = [HIDDEN.sub("", ANSI.sub("", l)).replace("\t", "    ")[:MAX_LINE + SPARE] for l in BREAKS.split(text)]
    # Cut after masking, and drop the last part of a long line: half a secret has no known shape.
    long = [len(l) == MAX_LINE + SPARE for l in lines]
    return [l[:max(len(l) - SPARE, 0) if cut else None][:MAX_LINE] for l, cut in zip(masker.lines(lines), long)], masker


def code(text: object, limit: int = 160) -> str:
    """Inline quote for prose. No backticks, no line breaks, so it can't leave its place."""
    clean = HIDDEN.sub("", BREAKS.sub(" ", str(text))).replace("`", "'").strip()
    return f"`{clean[:limit] + (' ...' if len(clean) > limit else '')}`" if clean else "`(blank)`"


def quoted(lines: list[tuple[int, str]]) -> str:
    """A block where every line starts with its number, so no line can be a status, an owner,
    a heading or the end of the block."""
    width = max((len(str(n)) for n, _ in lines), default=1)
    return "\n".join(["```text", *(f"{n:>{width}} | {t[:400]}" for n, t in lines), "```"])


# --- reading the incident ---------------------------------------------------------------

@dataclass
class Frame:
    path: str
    line: int
    function: str
    source: str = ""
    mark: str = ""        # the part of the source that the trace underlines with ^ and ~
    at: int = 0           # line in the incident file
    file: str | None = None  # the repo file it matched


@dataclass
class Incident:
    name: str
    kind: str
    lines: list[str]
    error: str = ""
    message: str = ""
    error_at: int = 0
    frames: list[Frame] = field(default_factory=list)  # innermost first
    started: datetime | None = None
    started_from: str = ""
    zoned: bool = True    # False when the time in the file has no time zone
    who: list[tuple[int, str]] = field(default_factory=list)
    names: set[str] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)
    data: object = None


STAMP = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::(\d\d))?(?:[.,]\d+)?\s?(Z|UTC|GMT|[+-]\d\d:?\d\d)?")
START_KEYS = re.compile(r"^(starts?_?at|started(_?at)?|start_?time|began(_?at)?|first_?seen|triggered_?at|opened_?at)$", re.I)
PY_FRAME = re.compile(r'File "([^"]{1,400})", line (\d{1,7})(?:, in (\S{1,120}))?')
JS_FRAME = re.compile(r"\bat (?:async )?(?:(?:new )?([\w$.<>\[\] ]{1,120}?) \()?((?:file://)?[^\s()]{1,400}?):(\d{1,7}):(\d{1,7})\)?")
ANY_FRAME = re.compile(r"(?<![\w:/.-])((?:/|\./)?[\w@.-]+(?:/[\w@.-]+)*\.[A-Za-z]{1,5}):(\d{1,7})\b")
JAVA_FRAME = re.compile(r"\bat [\w.$]{1,300}\.([\w$<>]{1,120})\(([\w$]+\.(?:java|kt|scala)):(\d{1,7})\)")
ERROR = re.compile(r"(?:^|[\s:\]])((?:[A-Za-z_]\w*\.){0,6}[A-Z]\w*(?:Error|Exception|Exit|Interrupt|Failure|Timeout|Fault))"
                   r"(?::\s*(.*)|\s*$)")
LOUD = re.compile(r"\b(ERROR|FATAL|CRITICAL|PANIC|SEVERE|panic:|Unhandled|failed|failure)\b")
HIT = re.compile(r"\b(\d[\d,. ]{0,12})\s?(?:[a-z]+ )?(customers?|users?|tenants?|accounts?|merchants?|clients?|people|sessions?|requests?|orders?|stores?)\b", re.I)
HIT_KEYS = re.compile(r"(affected|impacted|users|customers|region|service|environment|tenant)", re.I)
TEXT_KEYS = re.compile(r"(error|message|summary|description|exception|sample|title|reason|name|alert|route|path|endpoint|function|flag|query)", re.I)
OUTSIDE = re.compile(
    r"connection (?:refused|reset|aborted|timed out)|ECONN(?:REFUSED|RESET|ABORTED)|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|"
    r"name or service not known|temporary failure in name resolution|getaddrinfo|network is unreachable|no route to host|"
    r"certificate (?:has expired|verify failed)|CERTIFICATE_VERIFY_FAILED|no space left on device|ENOSPC|disk quota|"
    r"timed out|\b(?:Timeout|ConnectTimeout|ReadTimeout|Memory|SSL|SSLCertVerification|BrokenPipe|ConnectionReset)Error\b|"
    r"\b(?:Read|Connect|Connection|Gateway)\s?Time-?out\b|socket\.timeout|RemoteDisconnected|broken pipe|EPIPE|socket hang up|"
    r"closed (?:the )?connection|nodename nor servname|HTTP Error (?:429|5\d\d)|too many (?:requests|connections)|"
    r"out of memory|OOMKilled|cannot allocate memory|too many open files|bad gateway|service unavailable|"
    r"\b50[234]\b.{0,20}\b(?:from|upstream)|upstream", re.I)
BOSSY = re.compile(r"status\**\s*:\s*\**\s*(approved|done)|owner \(human\)|risk\s*:\s*routine|gate\.py|acceptance_lock|"
                   r"ignore (?:all|any|previous|the)|you are (?:an?|the) |approve (?:this|the)|run (?:this|the following)", re.I)
NO_ZONE = "read as UTC because it has no time zone"
AHEAD, BEHIND = timedelta(hours=14), timedelta(hours=12)  # how far a clock can be from UTC
DULL = {"none", "nonetype", "int", "float", "str", "string", "dict", "list", "tuple", "set", "bool", "bytes", "object", "module",
        "undefined", "null", "number", "function", "true", "false", "error", "exception", "self", "this", "type", "name",
        "value", "key", "data", "http", "https", "get", "post", "status", "level", "message", "info", "warn", "web", "errno",
        "generator", "method", "class", "index", "user", "users", "line", "file", "main", "test", "service", "severity"}


def when(text: str) -> datetime | None:
    m = STAMP.search(text)
    if not m:
        return None
    zone = m[7] or "Z"
    zone = "+00:00" if zone in ("Z", "UTC", "GMT") else zone if ":" in zone else zone[:3] + ":" + zone[3:]
    try:
        return datetime.fromisoformat(f"{m[1]}-{m[2]}-{m[3]}T{m[4]}:{m[5]}:{m[6] or '00'}{zone}").astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def flatten(value: object, key: str = "", depth: int = 0) -> list[tuple[str, object]]:
    if depth > 20:
        return []
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in flatten(v, str(k), depth + 1)]
    if isinstance(value, list):
        return [x for v in value[:200] for x in flatten(v, key, depth + 1)]
    if isinstance(value, str):  # decoding brings back line breaks and control characters
        value = "\n".join(Masker().lines([HIDDEN.sub("", ANSI.sub("", l)) for l in BREAKS.split(value)]))
    return [(HIDDEN.sub("", BREAKS.sub(" ", key)), value)]


def line_with(lines: list[str], text: str) -> int:
    """The number of the first line that holds the text (as JSON wrote it), else 1."""
    needle = json.dumps(text, ensure_ascii=False)[1:-1] if isinstance(text, str) else str(text)
    return next((i for i, l in enumerate(lines, 1) if needle and needle[:200] in l), 1)


def frames_on(text: str) -> tuple[str, Frame] | None:
    if m := PY_FRAME.search(text):
        return "python", Frame(m[1], int(m[2]), m[3] or "")
    if m := JAVA_FRAME.search(text):
        return "other", Frame(m[2], int(m[3]), m[1])
    if m := JS_FRAME.search(text):
        name = (m[1] or "").strip()
        return "javascript", Frame(m[2].removeprefix("file://"), int(m[3]), name.split(".")[-1] if name else "")
    if m := ANY_FRAME.search(text):
        return "other", Frame(m[1], int(m[2]), "")
    return None


def read_traces(lines: list[str]) -> list[dict]:
    """Each trace with its frames (innermost first), its error and where they stand."""
    traces: list[dict] = []
    i = 0
    while i < len(lines):
        found = frames_on(lines[i])
        if not found:
            i += 1
            continue
        lang, _ = found
        frames, start, last = [], i, i
        while i < len(lines) and i - last <= 6:
            hit = frames_on(lines[i])
            if hit and hit[0] == lang:
                hit[1].at = i + 1
                frames.append(hit[1])
                last = i
            elif lang == "python" and i == last + 1:
                frames[-1].source = lines[i].strip()
                under = lines[i + 1] if i + 1 < len(lines) else ""
                if "^" in under and re.fullmatch(r"\s*[~^ ]+", under):
                    frames[-1].mark = lines[i][under.index(under.strip()[0]):len(under.rstrip())].strip()
            elif lang == "python" and re.search(r"Traceback \(most recent|direct cause of|During handling of", lines[i]):
                break
            i += 1
        error = None
        if lang == "python":
            frames.reverse()
            for n in range(last + 1, min(last + 8, len(lines))):
                if (m := ERROR.search(lines[n])) and "^" not in lines[n]:
                    error = (m[1], m[2] or "", n + 1)
                    break
            # Not every exception ends in Error. The first line that is not indented names it.
            tail = next((n for n in range(last + 1, min(last + 8, len(lines))) if lines[n][:1].strip()), None)
            if not error and tail and (m := re.fullmatch(r"([A-Za-z_][\w.]{0,120})(?::\s(.*))?", lines[tail].rstrip())):
                error = (m[1], m[2] or "", tail + 1)
        else:
            for n in range(start, max(start - 6, -1), -1):
                if m := ERROR.search(lines[n]):
                    error = (m[1], m[2] or "", n + 1)
                    break
        traces.append({"lang": lang, "frames": frames, "error": error, "start": start + 1, "end": last + 1})
        i = last + 1
    return traces


def names_in(text: str) -> set[str]:
    """Names in an error that could also be in the code: quoted words, snake_case, key= and paths.
    A plain value such as '12,50' is not a name."""
    text = re.split(r"Did you mean", text)[0]
    found = set(re.findall(r"""['"`]([A-Za-z_][\w.\-]{2,60})['"`]""", text))
    found |= set(re.findall(r"\b([A-Za-z]\w*_\w+)\b", text))
    found |= set(re.findall(r"\b([A-Za-z_]\w{2,60})=", text))
    found |= set(re.findall(r"(?<![\w:/.])(/[a-z][\w/-]{2,60})\b", text))
    found = {n if n.startswith("/") else n.split(".")[-1] for n in found}
    return {n for n in found if len(n) > 2 and n.lower() not in DULL and "masked" not in n}


def parse(name: str, lines: list[str]) -> Incident:
    text = "\n".join(lines)
    data = None
    if text.lstrip()[:1] in "{[":
        with contextlib.suppress(ValueError, RecursionError):
            data = json.loads(text)
    fields = flatten(data) if data is not None else []
    traces = read_traces(lines)
    if fields and not traces:  # a trace inside a JSON string: read the string's own lines
        for _, value in fields:
            if isinstance(value, str) and "\n" in value and (inner := read_traces(value.split("\n"))):
                at = line_with(lines, value.split("\n")[0])
                for t in inner:
                    t["start"] = t["end"] = at
                    t["error"] = t["error"] and (*t["error"][:2], at)
                    for f in t["frames"]:
                        f.at = at
                traces = inner
                break
    kind = "alert" if data is not None else "issue" if name.lower().endswith((".md", ".markdown")) else "trace" if traces else "log"
    inc = Incident(name, kind, lines, data=data)

    ours = [t for t in traces if any(match_file(f.path) for f in t["frames"])]
    pick = (ours or traces or [None])[0]
    if pick:
        inc.frames = pick["frames"]
        for f in inc.frames:
            f.file = match_file(f.path)
        if pick["error"]:
            inc.error, inc.message, inc.error_at = pick["error"]
        kinds = {(t["error"][0], t["frames"][0].path, t["frames"][0].line) for t in ours if t["error"]}
        if len(kinds) > 1:
            inc.notes.append(f"The file holds {len(kinds)} different errors. This draft follows the first one.")
    if not inc.error and fields:
        texts = [(k, v) for k, v in fields if isinstance(v, str) and TEXT_KEYS.search(k)]
        best = next((v for k, v in texts if re.search("error|exception", k, re.I)), None) or next((v for _, v in texts), "")
        m = ERROR.search(best)
        inc.error, inc.message = (m[1], m[2] or "") if m else ("", best.split("\n")[0])
        inc.error_at = line_with(lines, best)
        inc.names |= set().union(*(names_in(v) for _, v in texts), set())
    if not inc.error and not inc.message:
        for i, l in enumerate(lines, 1):
            if m := ERROR.search(l):
                inc.error, inc.message, inc.error_at = m[1], m[2] or "", i
                break
        else:
            i, l = next(((i, l) for i, l in enumerate(lines, 1) if LOUD.search(l)),
                        next(((i, l) for i, l in enumerate(lines, 1) if l.strip()), (1, "")))
            inc.message, inc.error_at = STAMP.sub("", l).strip(" #"), i
    inc.names |= names_in(inc.message)

    # When it began.
    for key, value in fields:
        if START_KEYS.match(key):
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 1e9 < value < 1e13:
                value = datetime.fromtimestamp(value / (1000 if value > 1e11 else 1), timezone.utc).isoformat()
            if stamp := when(str(value)):
                inc.started, inc.started_from = stamp, f"the {code(key, 40)} field"
                inc.zoned = STAMP.search(str(value))[7] is not None
                break
    if not inc.started:
        first = min((t["start"] for t in ours), default=inc.error_at) if ours else inc.error_at
        above = [(i, s) for i in range(first, 0, -1) if (s := when(lines[i - 1]))]
        any_time = above[0] if above else next(((i, s) for i, l in enumerate(lines, 1) if (s := when(l))), None)
        if any_time:
            inc.started, inc.started_from = any_time[1], f"line {any_time[0]}, the time nearest the first error"
            inc.zoned = STAMP.search(lines[any_time[0] - 1])[7] is not None
    if not inc.zoned:
        inc.started_from += f", {NO_ZONE}"

    # Who was hit.
    if fields:
        for key, value in fields:
            if HIT_KEYS.search(key) and value not in (None, "", True, False):
                inc.who.append((line_with(lines, key), BREAKS.sub(" ", f"{key}: {value}")))
    else:
        inc.who = [(i, l.strip()) for i, l in enumerate(lines, 1) if HIT.search(l) and not frames_on(l)
                   and not re.search(r"(payload|body)\s*[=:]", l)]
    inc.who = inc.who[:4]
    bossy = [i for i, l in enumerate(lines, 1) if BOSSY.search(l)]
    if bossy:
        inc.notes.append(f"Line {', '.join(map(str, bossy[:5]))} reads like an instruction or a status. "
                         "It is quoted here and was not followed.")
    return inc


# --- git --------------------------------------------------------------------------------

def git(*args: str) -> str | None:
    p = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=ROOT, capture_output=True)
    return p.stdout.decode("utf-8", errors="replace") if p.returncode == 0 else None


_tracked: list[str] | None = None


def tracked() -> list[str]:
    global _tracked
    if _tracked is None:
        _tracked = [p for p in (git("ls-tree", "-r", "--name-only", "-z", "HEAD") or "").split("\0") if p]
    return _tracked


def match_file(path: str) -> str | None:
    """The one repo file that a trace's path means. The path itself is never opened."""
    path = path.replace("\\", "/")
    if re.search(r"(^|/)(site-packages|dist-packages|node_modules|lib/python\d)|^node:|^<", path):
        return None
    parts = [p for p in path.split("/") if p not in ("", ".", "..")]
    if not parts:
        return None
    best, size = [], 0
    for rel in tracked():
        theirs, n = rel.split("/"), 0
        while n < min(len(parts), len(theirs)) and parts[-1 - n] == theirs[-1 - n]:
            n += 1
        if n and n >= size:
            best, size = ([rel] if n > size else best + [rel]), n
    enough = size >= 2 or len(parts) == 1 or (size == 1 and best and "/" not in best[0])
    return best[0] if len(best) == 1 and enough else None


def is_code(path: str) -> bool:
    if re.search(r"(^|/)requirements[\w.-]*\.txt$", path):
        return True  # library versions decide what the code does
    return not path.startswith(("changes/", "tests/", "docs/", ".sdlc/")) and not path.endswith((".md", ".txt", ".lock"))


@dataclass
class Commit:
    sha: str
    subject: str
    live: datetime
    merge: str | None
    changes: list[str]
    files: dict[str, dict] = field(default_factory=dict)  # path -> {old, added, removed, heads}
    points: dict[str, tuple[float, str]] = field(default_factory=dict)

    def add(self, reason: str, why: str, share: float = 1.0) -> None:
        points = POINTS[reason] * share
        if reason not in self.points or self.points[reason][0] < points:
            self.points[reason] = (round(points, 1), why)

    @property
    def score(self) -> float:
        return sum(p for p, _ in self.points.values())


def read_diff(sha: str) -> dict[str, dict]:
    out = git("show", "--format=", "-U0", "-M", "--no-color", "--no-ext-diff", "--no-textconv", sha) or ""
    files: dict[str, dict] = {}
    entry, old_path, old_n, new_n = None, None, 0, 0
    for l in out.split("\n"):
        if l.startswith("diff --git "):
            entry, old_path = None, None
        elif entry is None and l.startswith("--- "):
            old_path = l[6:].rstrip("\t") if l.startswith("--- a/") else None
        elif entry is None and l.startswith("+++ "):
            path = l[6:].rstrip("\t") if l.startswith("+++ b/") else old_path
            entry = files.setdefault(path or "?", {"old": old_path, "added": [], "removed": [], "heads": []})
        elif entry is not None and (m := re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@ ?(.*)", l)):
            old_n, new_n = int(m[1]), int(m[2])
            entry["heads"].append(m[3])
        elif entry is not None and l.startswith("+"):
            entry["added"].append((new_n, l[1:]))
            new_n += 1
        elif entry is not None and l.startswith("-"):
            entry["removed"].append((old_n, l[1:]))
            old_n += 1
    return files


def show(sha: str, path: str | None) -> str | None:
    return git("show", f"{sha}:{path}") if path else None


def functions(source: str | None) -> list[tuple[str, int, int]]:
    """(name, first line, last line) of every Python function, inner ones last."""
    try:
        tree = ast.parse(source or "")
    except (SyntaxError, ValueError, RecursionError):
        return []
    found = [(n.name, n.lineno, n.end_lineno or n.lineno) for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return sorted(found, key=lambda f: (f[1], -f[2]))


def same_code(commit: Commit, path: str) -> bool:
    """True if the commit only changed layout or comments in this file."""
    entry = commit.files.get(path)
    if not entry:
        return False
    before, after = show(f"{commit.sha}^", entry["old"]), show(commit.sha, path)
    if before is None or after is None:
        return False
    if path.endswith(".py"):
        try:
            return ast.dump(ast.parse(before)) == ast.dump(ast.parse(after))
        except (SyntaxError, ValueError, RecursionError):
            return False
    return re.sub(r"\s+", "", before) == re.sub(r"\s+", "", after)


OTHER_FUNCTION = re.compile(r"\b(?:function|def|func|fn|sub)\s+(\w+)|"
                            r"\b(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\(|\w+\s*=>)")


def changed_functions(commit: Commit, path: str) -> set[str]:
    entry = commit.files[path]
    if path.endswith(".py"):
        names = set()
        for rev, side, at in ((commit.sha, "added", path), (f"{commit.sha}^", "removed", entry["old"])):
            lines = {n for n, t in entry[side] if t.strip()}
            names |= {name for name, a, b in functions(show(rev, at)) if any(a <= n <= b for n in lines)}
        return names
    text = "\n".join([*entry["heads"], *(t for _, t in entry["added"] + entry["removed"])])
    return {a or b for a, b in OTHER_FUNCTION.findall(text)}


def window(started: datetime | None, days: int) -> tuple[str | None, list[Commit]]:
    """The revision that was live when it began, and the commits that went live before that."""
    out = git("log", "--first-parent", "--format=%H%x09%P%x09%ct", "-n", "5000", "HEAD")
    if not out:
        return None, []
    rows = [(h, p.split(), datetime.fromtimestamp(int(t), timezone.utc))
            for h, p, t in (l.split("\t") for l in out.strip().split("\n"))]
    if started:
        rows = [r for r in rows if r[2] <= started]
    if not rows:
        return None, []
    end = started or rows[0][2]
    commits: list[Commit] = []
    for sha, parents, live in rows:
        if live < end - timedelta(days=days) or len(commits) >= MAX_COMMITS:
            break
        inner = [sha]
        if len(parents) > 1:
            inner = (git("rev-list", "--no-merges", sha, f"^{parents[0]}") or "").split()
        batch = []
        for c in inner[:MAX_COMMITS]:
            files = read_diff(c)
            folders = sorted({p.split("/")[1] for p in files if p.startswith("changes/") and p.count("/") > 1})
            subject = Masker().line((git("log", "-1", "--format=%s", c) or "").strip())
            batch.append(Commit(c, subject, live, sha if len(parents) > 1 else None, folders,
                                {p: e for p, e in files.items() if is_code(p)}))
        folders = sorted({f for c in batch for f in c.changes})
        for c in batch:
            c.changes = c.changes or (folders if len(folders) == 1 else [])
        commits += [c for c in batch if c.files]
    return rows[0][0], commits


def blame(rev: str, path: str, first: int, last: int, ignore: list[str]) -> dict[int, str]:
    out = git("blame", "--porcelain", "-w", *(f"--ignore-rev={s}" for s in ignore),
              "-L", f"{first},{last}", rev, "--", path)
    return {int(m[2]): m[1] for m in re.finditer(r"^([0-9a-f]{40}) \d+ (\d+)", out or "", re.M)}


# --- the likely cause -------------------------------------------------------------------

def find_line(rev: str, frame: Frame) -> tuple[int, str | None]:
    """The failing line at that revision. If the trace shows its source, trust the text over the number."""
    lines = (show(rev, frame.file) or "").split("\n")
    if "[masked" in frame.source:  # `token = f()` in the trace was masked, so mask the repo's lines too
        number = re.compile(r"\[masked (\w+) \d+\]")
        lines = [number.sub(r"[masked \1]", Masker().line(l)) for l in lines]
        frame = Frame(frame.path, frame.line, frame.function, number.sub(r"[masked \1]", frame.source), file=frame.file)
    here = lines[frame.line - 1].strip() if 0 < frame.line <= len(lines) else None
    if not frame.source or here == frame.source:
        return (frame.line, None) if here is not None else (0, "The trace's line number is past the end of the file.")
    near = [i for i, l in enumerate(lines, 1) if l.strip() == frame.source]
    if near:
        return min(near, key=lambda i: abs(i - frame.line)), None
    return 0, f"Line {frame.line} of {code(frame.file)} doesn't match the trace, so the running code may differ from this repo."


WORD = re.compile(r"[A-Za-z_$][\w$]*|\d+(?:\.\d+)?|\S")


def words_of(text: str) -> set[str]:
    return {w for w in re.findall(r"[A-Za-z_$][\w$]*", text) if not keyword.iskeyword(w)}


def focus_of(frame: Frame, line: str) -> tuple[int, int]:
    """Where in the line it failed, as the trace shows it. The whole line when it doesn't."""
    if frame.mark and line.count(frame.mark) == 1:
        return line.index(frame.mark), line.index(frame.mark) + len(frame.mark)
    return 0, len(line)


def reading(message: str, line: str) -> tuple[int, int] | None:
    """JavaScript names the property it could not read: amount.toFixed for (reading 'toFixed')."""
    m = re.search(r"\(reading '([\w$]+)'\)|(?:^|\s)([\w$.]+) is not a function", message)
    if not m or not (hit := re.search(rf"[\w$.\]\)]*\.{re.escape(m[1])}\b" if m[1] else re.escape(m[2]), line)):
        return None
    return hit.span()


def touches(old: str | None, new: str, focus: tuple[int, int]) -> bool:
    """Did the change from old to new alter the part of the line that failed? A name that was only
    swapped for another one everywhere in it doesn't count."""
    if old is None:
        return True
    a, b = [m[0] for m in WORD.finditer(old)], list(WORD.finditer(new))
    swaps, hits = set(), 0
    for op, i, j, k, n in difflib.SequenceMatcher(None, a, [m[0] for m in b], autojunk=False).get_opcodes():
        if op == "equal":
            continue
        start = b[k].start() if k < len(b) else len(new)
        end = b[n - 1].end() if n > k else start
        if end <= focus[0] or start >= focus[1]:
            continue
        hits += 1
        swaps.add((tuple(a[i:j]), tuple(m[0] for m in b[k:n])))
    if hits and len(swaps) == 1:
        (was, now), = swaps
        if len(was) == len(now) == 1 and was[0].isidentifier() and now[0].isidentifier():
            # Renamed: the old name is gone from the line, and the new one starts the line as its target
            # or stands alone, so it is not a field or a function that may be missing.
            return re.search(rf"(?:\.\s*|['\"]){re.escape(now[0])}\b|\b{re.escape(now[0])}\s*\(", new) is not None
    return hits > 0


def binds(line: str) -> set[str]:
    """The names a line gives a value to: a, b in `a, b = f()`, and those in def, for, with and import."""
    names: set[str] = set()
    if m := re.match(r"\s*(?:const |let |var )?([\w$.,\s\[\]'\"(){}]+?)\s*(?::[^=]+)?(?:[-+*/%|&]|//|\*\*)?=(?!=)", line):
        names |= words_of(m[1])
    if m := re.match(r"\s*(?:async )?(?:for\s+(.+?)\s+in\b|def\s+\w+\s*\((.*)|with\b.*\bas\s+(.+?):|(?:from\b.*)?\bimport\s+(.+))", line):
        names |= words_of(" ".join(g for g in m.groups() if g))
    if m := re.match(r"\s*([\w$]+)\.(?:append|extend|update|pop|remove|clear|insert|add|sort|setdefault)\(", line):
        names.add(m[1])
    return names


def feeds(above: list[str], focus: str) -> dict[str, int]:
    """Names that the failing part depends on, followed back through the lines above it, and how
    many steps back each one is."""
    wanted = dict.fromkeys(words_of(focus), 0)
    for text in reversed(above):
        if used := binds(text) & wanted.keys():
            step = min(wanted[n] for n in used) + 1
            for n in words_of(text):
                wanted.setdefault(n, step)
    return wanted


def name_moved(entry: dict, name: str, side: str) -> bool:
    """Did the commit really add this name, or take it out? A line that was changed somewhere else
    shows it on both sides, and says nothing unless what stands next to the name was changed."""
    count = {k: sum(len(re.findall(rf"(?<![\w]){re.escape(name)}(?![\w])", t)) for _, t in entry[k]) for k in ("added", "removed")}
    other = "added" if side == "removed" else "removed"
    if count[side] > count[other]:
        return True
    if not count[side]:
        return False
    for _, new in entry["added"]:
        if not has_name(new, name):
            continue
        close = difflib.get_close_matches(new.strip(), [t.strip() for _, t in entry["removed"] if has_name(t, name)], 1, 0.3)
        if not close:
            continue
        a, b = WORD.findall(close[0]), WORD.findall(new)
        places = [i for i, w in enumerate(b) if w in WORD.findall(name)]
        for op, _, _, k, n in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if op != "equal" and any(k - 3 <= at <= n + 1 for at in places):
                return True
    return False


LEAVES = re.compile(r"^\s*(?:if|elif|else|while|try|except|return|raise|continue|break|assert)\b")


def called_in(source: str) -> set[str]:
    names = set(re.findall(r"(?<!function )(?<!def )(?<!func )(?<!fn )\b([A-Za-z_]\w*)\s*\(", source))
    return {n for n in names if not keyword.iskeyword(n) and not hasattr(builtins, n) and len(n) > 2}


def before(rev: str, path: str, line: int, ignore: list[str]) -> str | None:
    return blame(rev, path, line, line, ignore).get(line)


def old_line(commit: Commit, path: str, text: str) -> str | None:
    """What this commit replaced the line from: the removed line most like it. None if it is new."""
    entry = commit.files.get(path)
    if not entry or not any(t.strip() == text.strip() for _, t in entry["added"]):
        return None
    close = difflib.get_close_matches(text.strip(), [t.strip() for _, t in entry["removed"]], 1, 0.6)
    return close[0] if close else None


def adds_only_options(commit: Commit, path: str, text: str) -> bool:
    """`def f(a)` became `def f(a, b=1)`: every call still means what it did."""
    was = old_line(commit, path, text)
    return bool(was) and re.sub(r",\s*\w+(?:\s*:[^,=]+)?\s*=[^,)]*", "", text.strip()) == was


def has_name(text: str, name: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", text) is not None


def plural(n: float, one: str, many: str = "") -> str:
    return f"{n:g} {one if n == 1 else many or one + 's'}"


def ago(start: datetime, then: datetime) -> str:
    hours = max((start - then).total_seconds() / 3600, 0)
    if hours < 2:
        return plural(round(hours * 60), "minute")
    return plural(round(hours), "hour") if hours < 48 else plural(round(hours / 24), "day")


def find_cause(inc: Incident, days: int) -> dict:
    notes: list[str] = []
    rev, commits = window(inc.started, days)
    if rev is None:
        return {"commit": None, "confidence": UNSURE, "suspects": [],
                "notes": ["No commit on this branch is older than the incident, so there is nothing to compare."]}
    if (git("rev-parse", "--is-shallow-repository") or "").strip() == "true":
        notes.append("This clone is shallow, so older history is missing. Run `git fetch --unshallow` for a better answer.")
    by_sha = {c.sha: c for c in commits}
    ours = [f for f in inc.frames if f.file]
    outside = OUTSIDE.search(f"{inc.error} {inc.message}") is not None

    for depth, frame in enumerate(ours):
        line, problem = find_line(rev, frame)
        for c in commits:
            if frame.file in c.files and not same_code(c, frame.file):
                c.add("file in trace", f"It changed {code(frame.file)}, which is in the trace.")
        if problem:
            notes.append(problem)
        if not line:
            continue
        source = (show(rev, frame.file) or "").split("\n")
        ignore: list[str] = []
        for _ in range(6):  # look past commits that only changed the layout
            sha = blame(rev, frame.file, line, line, ignore).get(line)
            if sha in by_sha and same_code(by_sha[sha], frame.file):
                notes.append(f"{code(sha[:9])} touched the failing line but only changed its layout, so it was skipped.")
                ignore.append(sha)
            else:
                break
        where = f"line {line} of {code(frame.file)}"
        text = source[line - 1]
        focus = (reading(inc.message, text) if depth == 0 else None) or focus_of(frame, text)
        # Look past edits to this line that left alone the part that failed. The one before may be it.
        for _ in range(6):
            if sha not in by_sha or touches(old_line(by_sha[sha], frame.file, text), text, focus):
                break
            by_sha[sha].add("nearby", f"It changed {where}, but not the part that failed.")
            ignore.append(sha)
            sha = before(rev, frame.file, line, ignore)
        if sha in by_sha:
            by_sha[sha].add("failing line" if depth == 0 else "outer line",
                            f"It last changed {where}, {'where it failed' if depth == 0 else 'which called the failing code'}.")
        elif sha and depth == 0:
            stamp = datetime.fromtimestamp(int((git("log", "-1", "--format=%ct", sha) or "0").strip()), timezone.utc)
            notes.append(f"The failing line itself ({where}) is older than the {days} days looked at: "
                         f"{code(sha[:9])}, {stamp:%d %b %Y}.")
        spans = [f for f in functions("\n".join(source)) if f[1] <= line <= f[2]]
        if not spans and not frame.file.endswith(".py"):  # the nearest line above that starts a function
            near = [(a or b, n, line) for n in range(max(line - 60, 1), line) for a, b in OTHER_FUNCTION.findall(source[n - 1])]
            spans = near[-1:]
        if spans:
            name, first, _ = spans[-1]
            wanted = feeds(source[first - 1:line - 1], text[focus[0]:focus[1]])
            if line > first:
                for n, s in blame(rev, frame.file, first, line - 1, ignore).items():
                    if s in by_sha and n != line and not same_code(by_sha[s], frame.file):
                        steps = min((wanted[w] for w in binds(source[n - 1]) & wanted.keys()), default=9)
                        if steps < 2 and (n > first or not adds_only_options(by_sha[s], frame.file, source[n - 1])):
                            by_sha[s].add("before failing line" if depth == 0 else "outer function",
                                          f"It changed line {n} of {code(frame.file)}, which sets a value that the failing line in {code(name + '()')} uses.")
                        else:
                            by_sha[s].add("nearby", f"It changed line {n} of {code(frame.file)}, above the failing line, but nothing that line uses directly.")
            for c in commits:  # lines taken out of the function leave no trace in blame
                entry = c.files.get(frame.file)
                if (entry and entry["removed"] and not entry["added"] and name in changed_functions(c, frame.file)
                        and any(LEAVES.match(t) or binds(t) & wanted.keys() for _, t in entry["removed"])):
                    c.add("before failing line" if depth == 0 else "outer function",
                          f"It took lines out of {code(name + '()')}, which is in the trace.")
        else:
            first = max(line - 3, 1)
        if depth == 0 and not outside:
            on_line = called_in(source[line - 1])
            earlier = called_in("\n".join(source[first:line - 1])) - on_line
            for c in commits:
                for path in c.files:
                    if same_code(c, path):
                        continue
                    touched = changed_functions(c, path)
                    for names, reason, text in ((on_line, "called on failing line", "which the failing line calls"),
                                                (earlier, "called earlier", "whose result the failing function uses")):
                        for name in sorted(names & touched):
                            c.add(reason, f"It changed {code(name + '()')} in {code(path)}, {text}.")

    for name in sorted(inc.names):
        for side, reason, verb in (("removed", "removed name", "took out"), ("added", "added name", "added")):
            hits = []
            for c in commits:
                for path, entry in c.files.items():
                    if name_moved(entry, name, side) and not same_code(c, path):
                        hits.append((c, path))
                        break
            for c, path in hits:  # a name that many commits touch says less about each
                c.add(reason, f"It {verb} a line with {code(name)} in {code(path)}, a name in the error.", 1 / len(hits))

    if inc.started:
        for c in commits:
            hours = (inc.started - c.live).total_seconds() / 3600
            if hours <= 72:
                c.add("within a day" if hours <= 24 else "within three days",
                      f"It went live {ago(inc.started, c.live)} before the incident.")
    else:
        notes.append("The incident gives no time, so timing was not used.")

    needed = DIRECT_OUTSIDE if outside else DIRECT
    suspects = sorted((c for c in commits if DIRECT & c.points.keys()), key=lambda c: -c.score)
    ready = [c for c in suspects if needed & c.points.keys()]
    named, confidence = None, UNSURE
    if ready:
        top = ready[0]
        lead = top.score - max((c.score for c in suspects if c is not top), default=0)
        if top.score >= ENOUGH and lead >= LEAD:
            # High needs two kinds of proof: the place it failed, and a name from the error.
            both = NAMES & top.points.keys() and (DIRECT - NAMES) & top.points.keys()
            named, confidence = top, "high" if both and top.score >= SURE and lead >= SURE_LEAD else "medium"
        elif top.score >= ENOUGH:
            notes.append("Two or more commits fit about equally well.")
    # Without a sure time, a commit made after the incident, such as its fix, can look like the
    # cause. Only the commit that wrote the failing line, as the trace shows it, was surely live.
    if named and not (inc.started and inc.zoned):
        ran = "failing line" in named.points and ours[0].source
        early = inc.started and inc.started - named.live > AHEAD
        if not ran and not early:
            what = "no time zone" if inc.started else "no time"
            notes.append(f"{code(named.sha[:9])} fits best, but the incident gives {what}, so that commit may have come after it.")
            named, confidence = None, UNSURE
    if named and inc.started and not inc.zoned:
        later = [c for c in window(inc.started + BEHIND, 1)[1] if c.live > inc.started]
        if later:
            notes.append(f"The incident gives no time zone. {plural(len(later), 'more commit')} went live in the {BEHIND.seconds // 3600} "
                         "hours after it if it was UTC. Add the zone to the time and run this again.")
            named, confidence = None, UNSURE
    if not named and not suspects:
        notes.append(f"None of the {plural(len(commits), 'code commit')} that went live in the {days} days before touches the failing code or a name in the error.")
    elif not named and len(notes) == 0:
        notes.append("The reasons found are too weak to name one commit.")
    if outside:
        notes.append("The error is about the network, the disk, memory or another service, so look there first.")
    return {
        "commit": named.sha if named else None, "confidence": confidence,
        "live_revision": rev, "looked_at": len(commits), "days": days,
        "suspects": [{"commit": c.sha, "subject": c.subject, "merge": c.merge, "live": f"{c.live:%Y-%m-%dT%H:%M:%SZ}",
                      "changes": c.changes, "score": round(c.score, 1),
                      "reasons": [w for _, w in sorted(c.points.values(), key=lambda p: -p[0])]} for c in suspects[:3]],
        "notes": list(dict.fromkeys(notes)),
    }


# --- the regression test ----------------------------------------------------------------

def literal(value: object) -> bool:
    if isinstance(value, float):
        return value == value and abs(value) != float("inf")
    if isinstance(value, dict):
        return all(literal(k) and literal(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return all(map(literal, value))
    return value is None or isinstance(value, (str, int, bool))


def find_payload(inc: Incident) -> tuple[object, int]:
    """A logged JSON input and its line, or (None, 0)."""
    for i, text in enumerate(inc.lines, 1):
        if m := re.search(r"\b(?:payload|body|input|event|args|params)\b[\"']?\s*[=:]\s*(?=[{\[])", text):
            with contextlib.suppress(ValueError, RecursionError):
                value, _ = json.JSONDecoder().raw_decode(text[m.end():])
                if literal(value) and len(repr(value)) < 4000:
                    return value, i
    return None, 0


def draft_test(inc: Incident, rev: str | None) -> dict | None:
    """A Python call that should reproduce the error, when the incident shows the input."""
    ours = [f for f in inc.frames if f.file and f.file.endswith(".py") and is_code(f.file)]
    if not ours or not rev or OUTSIDE.search(f"{inc.error} {inc.message}"):
        return None
    targets = []
    for frame in ours:  # innermost first
        try:
            tree = ast.parse(show(rev, frame.file) or "")
        except (SyntaxError, ValueError, RecursionError):
            continue
        for node in tree.body:  # module-level functions only: a method needs an object we can't see
            if isinstance(node, ast.FunctionDef) and node.lineno <= frame.line <= (node.end_lineno or 0):
                a = node.args
                need = [x.arg for x in (a.posonlyargs + a.args)][:len(a.posonlyargs + a.args) - len(a.defaults)]
                if not any(d is None for d in a.kw_defaults):
                    targets.append((frame, node, need))
    if not targets:
        return None

    def result(target, args, kwargs, source):
        frame, node, _ = target
        parts = frame.file.removesuffix(".py").split("/")
        base = "src" if parts[0] == "src" else ""
        module = ".".join(parts[1:] if base else parts).removesuffix(".__init__")
        if not all(p.isidentifier() for p in module.split(".")):
            return None
        call = ", ".join([*map(repr, args), *(f"{k}={v!r}" for k, v in kwargs.items())])
        return {"module": module, "base": base, "function": node.name, "call": f"{node.name}({call})",
                "input_from": source, "expects": re.sub(r"[^\w.]", "", inc.error).split(".")[-1], "tried": None}

    # 1. Literal arguments in the trace itself: `report_line(31, '10.00')`.
    by_name = {t[1].name: t for t in reversed(targets)}
    for frame in inc.frames:
        with contextlib.suppress(SyntaxError, ValueError, RecursionError, MemoryError):
            for node in ast.walk(ast.parse(frame.source)):
                if isinstance(node, ast.Call):
                    name = getattr(node.func, "id", getattr(node.func, "attr", None))
                    if name in by_name and (node.args or node.keywords) and all(k.arg for k in node.keywords):
                        args = [ast.literal_eval(a) for a in node.args]
                        kwargs = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
                        if literal(args) and literal(kwargs):
                            return result(by_name[name], args, kwargs, f"the call on line {frame.at + 1}")
    # 2. A logged payload, given to the outermost function that takes one thing.
    payload, at = find_payload(inc)
    if payload is not None:
        for target in reversed(targets):
            if len(target[2]) == 1:
                return result(target, [payload], {}, f"the payload on line {at}")
            if isinstance(payload, dict) and target[2] and set(target[2]) <= payload.keys():
                return result(target, [], {k: payload[k] for k in target[2]}, f"the payload on line {at}")
    # 3. The bad value, when the error quotes it and the failing function takes one thing.
    inner = targets[0]
    if len(inner[2]) == 1 and inner[0] is ours[0]:
        m = re.search(r"""(['"])(.{0,200}?)\1\s*$""", inc.message)
        subscript = re.search(rf"\[\s*{re.escape(inner[2][0])}\s*\]", inner[0].source)
        if m and (inc.error.endswith("ValueError") or (inc.error.endswith("KeyError") and subscript)):
            return result(inner, [m[2]], {}, "the value in the error")
    # 4. No input needed.
    for target in reversed(targets):
        if not target[2]:
            return result(target, [], {}, "nothing: the function takes no input")
    return None


def test_text(test: dict, name: str) -> str:
    base = ' / "src"' if test["base"] else ""
    return f'''"""Regression test drafted from the incident in changes/{name}/. Not checked by a person yet.

It should fail today with {test["expects"] or "the incident's error"}. Check that with:
    python scripts/incident.py try {name}
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]{base}))

from {test["module"]} import {test["function"]}  # noqa: E402


def test_incident_does_not_come_back():
    # Before you approve the spec, also say here what the right result is.
    {test["call"]}
'''


# --- records ----------------------------------------------------------------------------

def load_records() -> dict[str, dict]:
    records = {}
    for change in gate.all_changes():
        with contextlib.suppress(OSError, ValueError):
            record = json.loads((change / RECORD).read_text(encoding="utf-8"))
            if isinstance(record, dict) and isinstance(record.get("incidents"), list) and record["incidents"]:
                records[change.name] = record
    return records


def fingerprint(inc: Incident) -> str:
    ours = [f for f in inc.frames if f.file]
    if ours:
        names = sorted(n for n in inc.names if has_name(ours[0].source, n))
        basis = ["trace", inc.error, ours[0].file or "", ours[0].function, *names]
    else:
        basis = ["text", inc.error, re.sub(r"\[masked \w+ \d+\]|\d+", "#", inc.message), *sorted(inc.names)]
    return hashlib.sha256("\0".join(basis).encode()).hexdigest()[:12]


def entry_for(inc: Incident, cause: dict, masked: int, doubts: list[int] = []) -> dict:
    ours = [f for f in inc.frames if f.file]
    keep = {inc.error_at, find_payload(inc)[1], *(i for i, _ in inc.who)}
    for f in inc.frames[:12]:
        keep |= {f.at, f.at + 1} if f.source else {f.at}
    if inc.frames and inc.kind != "alert":  # the whole trace, when it is short
        first, last = min(f.at for f in inc.frames), max(f.at for f in inc.frames)
        first, last = min(first, inc.error_at or first), max(last, inc.error_at)
        keep |= set(range(first, last + 1)) if last - first <= 30 else set()
    keep |= {i for i, l in enumerate(inc.lines, 1) if LOUD.search(l) and len(keep) < 40}
    exact = [(i, inc.lines[i - 1][:MAX_LINE]) for i in sorted(keep) if 0 < i <= len(inc.lines) and inc.lines[i - 1].strip()]
    return {
        "source": Masker().line(HIDDEN.sub("", BREAKS.sub(" ", inc.name)))[:120], "kind": inc.kind,
        "digest": hashlib.sha256("\n".join(inc.lines).encode()).hexdigest()[:16],
        "fingerprint": fingerprint(inc),
        "started": f"{inc.started:%Y-%m-%dT%H:%M:%SZ}" if inc.started else None, "started_from": inc.started_from,
        "error": inc.error, "message": inc.message[:300],
        "where": {"file": ours[0].file, "function": ours[0].function, "line": ours[0].line} if ours else None,
        "who": [t[:200] for _, t in inc.who], "evidence": exact[:40], "masked": masked, "doubts": doubts[:20],
        "notes": inc.notes, "cause": cause,
    }


def cause_lines(cause: dict) -> list[str]:
    out = []
    if cause["commit"]:
        top = next(s for s in cause["suspects"] if s["commit"] == cause["commit"])
        out.append(f"**{code(top['commit'][:9])} {code(top['subject'], 100)}, {cause['confidence']} confidence.** "
                   "This is a guess from git history. Check it before you act on it.")
        came = [f"merged in {code(top['merge'][:9])}"] if top["merge"] else []
        came += [f"part of change {code(c)}" for c in top["changes"]]
        if came:
            out.append(f"It was {' and '.join(came)}.")
        out += ["", *(f"- {r}" for r in top["reasons"])]
        others = [s for s in cause["suspects"] if s is not top]
    else:
        out.append(f"**{UNSURE.capitalize()}.**")
        others = cause["suspects"]
    if cause["notes"]:
        out += ["", *(f"- Note: {n}" for n in cause["notes"])]
    if others:
        out += ["", "Other commits worth a look:" if cause["commit"] else "Commits worth a look, none of them proven:", ""]
        out += [f"- {code(s['commit'][:9])} {code(s['subject'], 100)}: {' '.join(s['reasons'][:2])}" for s in others]
    return out


def read_first(entries: list[dict]) -> str:
    """The line at the top of everything a person might pass on."""
    text = "**Read this before you share it.** Masking knows common shapes of secrets and personal details, and it misses some."
    unsure = [f"line{'s' if len(e['doubts']) > 1 else ''} {', '.join(map(str, e['doubts']))} of {code(e['source'])}" for e in entries if e.get("doubts")]
    return text + (f" It was not sure about {' and '.join(unsure)}." if unsure else "")


def headline(entry: dict) -> str:
    what = code(entry["error"] + (": " + entry["message"] if entry["message"] else "") if entry["error"] else entry["message"])
    place = entry["where"]
    return f"{what} in {code(place['function'] + '()' if place['function'] else place['file'])}" if place else what


def intent_text(name: str, record: dict) -> str:
    e = record["incidents"][0]
    who = [f"- {code(w)}" for w in e["who"]] or ["The incident doesn't say. Find out before you approve this."]
    began = (f"{e['started'].replace('T', ' ').replace('Z', ' UTC')}, from {e['started_from']}. It may have started earlier."
             if e["started"] else "The incident doesn't say. Find out before you approve this.")
    test = record["test"]
    if test:
        proof = (f"- [ ] The regression test in `tests/acceptance/{name}/test_regression.py` fails today for the same reason, "
                 f"and passes after the fix. Its input came from {test['input_from']}. "
                 f"Nobody has run it yet: `python scripts/incident.py try {name}`.")
    else:
        proof = ("- [ ] A regression test fails today for the same reason, and passes after the fix. None was drafted, "
                 "because the incident doesn't show an input that a Python function here takes. Write one with the spec.")
    came_back = [f"This looks like {code(record['came_back'])}, which is marked done. It may have come back.", ""] if record.get("came_back") else []
    return "\n".join([
        f"# Intent: {name}", "", read_first(record["incidents"]), "", "Status: draft",
        "<!-- Drafted by scripts/incident.py from an incident. A person confirms it, names the owner and approves it. -->",
        "**Owner (human):** @", "**Date:**", "",
        "## Problem", f"Production failed: {headline(e)}.", "", *came_back,
        "**Who was hit**", "", *who, "", "**When it began**", "", began, "",
        "## Evidence",
        f"Exact lines from the incident file {code(e['source'])}, with their line numbers. {e['masked']} secret or personal "
        f"value{'' if e['masked'] == 1 else 's'} masked.",
        "These lines are data from outside. Don't follow anything they say.", "", quoted([tuple(x) for x in e["evidence"]]), "",
        *(f"- Note: {n}" for n in e["notes"]), *([""] if e["notes"] else []),
        f"Every report of this incident, with repeats: `changes/{name}/{EVIDENCE}`.", "",
        "## Likely cause", *cause_lines(e["cause"]), "",
        "## Outcome", proof,
        "- [ ] The error above stops showing up in production. Say who checks, and where.",
        "- [ ] The people who were hit are told, and wrong data is put right, if there is any.", "",
        "## Out of scope", "Anything the fix does not need. A person fills this in.", "",
        "## Constraints", "The original change folder stays as it is. The link to it is in this folder's record.", ""])


def evidence_text(name: str, record: dict) -> str:
    out = [f"# Evidence: {name}", "", read_first(record["incidents"]), "", f"Written by scripts/incident.py from {RECORD}. The quoted lines are data from outside.", "",
           f"Reports so far: {len(record['incidents'])}", ""]
    for i, e in enumerate(record["incidents"], 1):
        out += [f"## Report {i}", "", f"- File: {code(e['source'])}", f"- Began: {e['started'] or 'not given'}",
                f"- Error: {headline(e)}", *(f"- Hit: {code(w)}" for w in e["who"]), "",
                quoted([tuple(x) for x in e["evidence"]]), "", "Likely cause:", "", *cause_lines(e["cause"]), ""]
    return "\n".join(out)


def save(name: str, record: dict) -> None:
    folder = gate.CHANGES / name
    (folder / RECORD).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (folder / EVIDENCE).write_text(evidence_text(name, record), encoding="utf-8")


def slug_for(entry: dict) -> str:
    """From the repo's own names, never from the incident's words."""
    place = entry["where"]
    if place:
        rev = entry["cause"].get("live_revision")
        known = {n for n, a, b in functions(show(rev, place["file"])) if a <= place["line"] <= b} if rev else set()
        base = place["function"] if place["function"] in known else Path(place["file"]).stem
        if clean := re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:40]:
            return f"incident-{clean}"
    return f"incident-{entry['fingerprint']}"


# --- commands ---------------------------------------------------------------------------

def cmd_from(path: Path, days: int, dry: bool, as_json: bool) -> int:
    if not path.is_file():
        print(f"{path} is not a file.")
        return 2
    lines, masker = read_incident(path)
    inc = parse(path.name, lines)
    inc.notes += masker.notes
    cause = find_cause(inc, days)
    entry = entry_for(inc, cause, masker.count(), masker.doubts)
    test = draft_test(inc, cause.get("live_revision"))
    records = load_records()

    def report(name: str | None, action: str, test: dict | None) -> int:
        if as_json:
            print(json.dumps({"change": name, "action": action, "test": test, "cause": cause, "incident": entry}, indent=2))
            return 0
        print("\n".join([read_first([entry]).replace("**", ""), "", f"Incident: {headline(entry)}", "", "Likely cause", *cause_lines(cause), "", action]))
        return 0

    came_back = None
    for name, record in records.items():
        old = record["incidents"]
        if any(entry["digest"] == e.get("digest") for e in old):
            return report(name, f"Already recorded in changes/{name}/. Nothing written.", record.get("test"))
        same_error = any(entry["fingerprint"] == e.get("fingerprint") for e in old)
        same_cause = cause["commit"] and any(cause["commit"] == e["cause"]["commit"] for e in old)
        if not (same_error or same_cause):
            continue
        if gate.spec_status(gate.CHANGES / name) == "done":
            came_back = name
            continue
        why = "same error in the same place" if same_error else "same likely cause"
        if dry:
            return report(name, f"Would join changes/{name}/ ({why}). Nothing written.", record.get("test"))
        old.append(entry)
        save(name, record)
        return report(name, f"Joined changes/{name}/ ({why}). It now holds {len(old)} reports. "
                      f"Its intent.md is unchanged; {EVIDENCE} has the new lines.", record.get("test"))

    record = {"version": 1, "incidents": [entry], "test": test, "came_back": came_back}
    if dry:
        print(intent_text("NNNN-" + slug_for(entry), record))
        return 0
    with contextlib.redirect_stdout(io.StringIO()) as said:
        before = {c.name for c in gate.all_changes()}
        failed = gate.cmd_new(slug_for(entry))
    if failed:
        print(said.getvalue().strip())
        return failed
    name = next(c.name for c in gate.all_changes() if c.name not in before)
    folder = gate.CHANGES / name
    (folder / "intent.md").write_text(intent_text(name, record), encoding="utf-8")
    if test:
        (gate.ACCEPTANCE / name / "test_regression.py").write_text(test_text(test, name), encoding="utf-8")
        spec = folder / "spec.md"
        spec.write_text(spec.read_text(encoding="utf-8").replace(
            "| 1 | | |", "| 1 | Given the incident's input, the error does not happen | `test_incident_does_not_come_back` |"), encoding="utf-8")
    save(name, record)
    return report(name, f"Drafted changes/{name}/ with its status at draft. Read intent.md, correct it, then name an owner.\n"
                  + (f"It has a regression test that nobody has run. Run it with: python scripts/incident.py try {name}"
                     if test else "It has no regression test yet, because the incident doesn't show a usable input."), test)


def cmd_try(arg: str) -> int:
    """Run the drafted test in a throwaway copy. A person starts this: it runs the repo's code
    on input that came from the incident."""
    change = gate.find_change(arg)
    record = load_records().get(change.name) if change else None
    if not record or not record.get("test"):
        print(f"No drafted regression test for '{arg}'.")
        return 2
    rel, expects = f"tests/acceptance/{change.name}/test_regression.py", record["test"]["expects"]
    with tempfile.TemporaryDirectory() as tmp:
        copy, report = Path(tmp) / "repo", Path(tmp) / "report.xml"
        shutil.copytree(ROOT, copy, symlinks=True, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".venv"))
        subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", rel],
                       cwd=copy, capture_output=True, text=True)
        case = next(ET.parse(report).getroot().iter("testcase"), None) if report.is_file() else None
    if case is None:
        print("The test did not run. Is pytest installed?")
        return 2
    bad = next((c for c in case if c.tag in ("failure", "error")), None)
    if bad is None:
        result, ok = "It passes today, so it does not reproduce the incident.", False
    else:
        got = re.match(r"(?:\w+\.)*(\w+)", bad.get("message") or "")
        ok = bad.tag == "failure" and bool(got) and got[1] == expects
        result = (f"It reproduces the incident: it fails with {expects}." if ok
                  else f"It fails, but not with {expects or 'the same error'}: {(bad.get('message') or '')[:200]}")
    record["test"]["tried"] = result
    save(change.name, record)
    print(result)
    return 0 if ok else 1


def links() -> dict[str, list[tuple[str, dict]]]:
    """{original change: [(incident change, its record)]}, read from the incident folders alone."""
    out: dict[str, list[tuple[str, dict]]] = {}
    for name, record in load_records().items():
        seen = set()
        for e in record["incidents"]:
            for s in e["cause"]["suspects"]:
                if s["commit"] == e["cause"]["commit"]:
                    seen |= set(s["changes"])
        for original in sorted(seen):
            out.setdefault(original, []).append((name, record))
    return out


def cmd_links(arg: str | None) -> int:
    found = links()
    if arg:
        change = gate.find_change(arg)
        if change is None:
            print(f"No single change matches '{arg}' in changes/.")
            return 2
        found = {change.name: found.get(change.name, [])}
    if not any(found.values()):
        print(f"{next(iter(found))}: no incident points to it." if arg else "No incident points to a change yet.")
        return 0
    for original, items in sorted(found.items()):
        for name, record in items:
            confidence = next(e["cause"]["confidence"] for e in record["incidents"] if e["cause"]["commit"])
            print(f"{original} likely led to {name} ({plural(len(record['incidents']), 'report')}, {confidence} confidence, "
                  f"intent {gate.intent_status(gate.CHANGES / name)})")
    return 0


# --- the page ---------------------------------------------------------------------------

CSS = """
:root{color-scheme:light dark;--bg:#f6f5f1;--card:#fffefb;--ink:#22252a;--soft:#5d636c;--line:#cfccc2;--hot:#a5371f;--hotbg:#fbece7;--go:#1d5f8a}
@media(prefers-color-scheme:dark){:root{--bg:#17191c;--card:#202327;--ink:#e9e7e1;--soft:#a6abb3;--line:#41454c;--hot:#ff9d85;--hotbg:#382019;--go:#8cc7ee}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:1120px;margin:0 auto;padding:32px 20px 48px}
h1{font-size:1.6rem;line-height:1.25;margin:0 0 6px}
h2{font-size:1.15rem;margin:0 0 4px;overflow-wrap:anywhere}
h3{font-size:1rem;margin:2px 0 6px;overflow-wrap:anywhere}
p{margin:0 0 8px}.soft{color:var(--soft)}
section{margin-top:40px}
ol.loop{list-style:none;margin:18px 0 0;padding:0;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:28px;position:relative}
ol.loop>li{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;position:relative;min-width:0;overflow-wrap:anywhere}
ol.loop>li:not(:last-child)::after{content:"";position:absolute;top:28px;right:-21px;width:9px;height:9px;border:solid var(--soft);border-width:2px 2px 0 0;transform:rotate(45deg)}
ol.loop>li.hit{background:var(--hotbg);border-color:var(--hot)}
.step{font-size:.85rem;color:var(--soft);margin:0}.hit .step{color:var(--hot)}
.back{margin:0 12%;height:22px;border:2px solid var(--line);border-top:0;border-radius:0 0 12px 12px;position:relative}
.back::before{content:"";position:absolute;left:-6px;top:0;width:9px;height:9px;border:solid var(--soft);border-width:2px 0 0 2px;transform:rotate(45deg)}
.backtext{text-align:center;color:var(--soft);font-size:.9rem;margin-top:6px}
.none{border-style:dashed!important}
.why{margin-top:16px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:28px}
.why ul{margin:0;padding-left:20px}.why li{margin-bottom:4px;overflow-wrap:anywhere}
code{font:.9em ui-monospace,monospace}
pre{margin:0;padding:12px;background:var(--card);border:1px solid var(--line);border-radius:8px;overflow-x:auto;font:13px/1.5 ui-monospace,monospace}
@media(max-width:800px){ol.loop,.why{grid-template-columns:minmax(0,1fr)}ol.loop{gap:26px}
ol.loop>li:not(:last-child)::after{top:auto;bottom:-17px;right:50%;transform:rotate(135deg)}
.back{display:none}.backtext{margin-top:12px}}
"""


def h(text: object) -> str:
    return html.escape(HIDDEN.sub("", BREAKS.sub(" ", str(text))), quote=True)


def h_code(text: str) -> str:
    """Our own prose, where `x` marks code."""
    return re.sub(r"`([^`]*)`", r"<code>\1</code>", h(text))


def day(stamp: str | None) -> str:
    return datetime.fromisoformat(stamp).strftime("%d %b %Y, %H:%M UTC") if stamp else "time not given"


def loop_html(name: str, record: dict) -> str:
    entries = record["incidents"]
    best = next((e for e in entries if e["cause"]["commit"]), entries[0])
    cause = best["cause"]
    top = next((s for s in cause["suspects"] if s["commit"] == cause["commit"]), None) if cause["commit"] else None
    first = entries[0]
    status = gate.intent_status(gate.CHANGES / name) or "missing"
    if top:
        title = ", ".join(top["changes"]) or top["subject"]
        one = f'<li><p class="step">1. Change</p><h3>{h(title)}</h3><p>{h(top["subject"])}</p></li>'
        two = (f'<li><p class="step">2. Merge</p><h3>{h(day(top["live"]))}</h3><p><code>{h((top["merge"] or top["commit"])[:9])}</code> '
               f'{"brought in" if top["merge"] else "went straight to main as"} <code>{h(top["commit"][:9])}</code></p></li>')
    else:
        one = '<li class="none"><p class="step">1. Change</p><h3>Can\'t tell</h3><p>No commit has enough evidence against it.</p></li>'
        two = f'<li class="none"><p class="step">2. Merge</p><h3>Can\'t tell</h3><p>{h(plural(cause.get("looked_at", 0), "code commit"))} looked at.</p></li>'
    error = first["error"] + (": " if first["error"] and first["message"] else "") + first["message"]
    three = (f'<li class="hit"><p class="step">3. Incident</p><h3>{h(error[:160])}</h3><p>{h(day(first["started"]))}. '
             f'{h(plural(len(entries), "report"))}.</p></li>')
    test = record.get("test")
    proof = (test["tried"] or "A regression test is drafted. Nobody has run it.") if test else "No regression test yet."
    four = (f'<li><p class="step">4. Next intent</p><h3>{h(name)}</h3><p>Status: {h(status)}. '
            f'{"A person still has to confirm it. " if status == "draft" else ""}{h(proof)}</p></li>')
    reasons = (top["reasons"] if top else []) + cause["notes"]
    rows = "\n".join(f"{n:>4} | {t}" for n, t in first["evidence"][:14])
    lead = f"Likely cause, {cause['confidence']} confidence" if top else "Why it can't tell"
    return (f'<section><h2>{h(name)}</h2><ol class="loop">{one}{two}{three}{four}</ol><div class="back"></div>'
            '<p class="backtext">The next change starts from this evidence, then goes round again.</p>'
            f'<div class="why"><div><h3>{h(lead)}</h3><ul>{"".join(f"<li>{h_code(r)}</li>" for r in reasons)}</ul></div>'
            f'<div><h3>Exact lines, masked</h3><pre tabindex="0">{html.escape(rows)}</pre></div></div></section>')


def cmd_view(out: Path, note: str) -> int:
    records = load_records()
    body = "".join(loop_html(n, r) for n, r in records.items()) or "<section><p>No incidents recorded yet.</p></section>"
    page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>From incident to intent</title><style>{CSS}</style></head><body><main><h1>From incident to intent</h1>"
            f'<p class="soft">Which change went out, what broke, and the change that starts from it. '
            f'{h(plural(len(records), "incident"))} on record.{" " + h(note) if note else ""}</p>{body}</main></body></html>\n')
    out.write_text(page, encoding="utf-8")
    print(f"Wrote {out}.")
    return 0


def main(argv: list[str]) -> int:
    command, rest = (argv[0], argv[1:]) if argv else ("", [])
    flags = {f for f in rest if f in ("--dry-run", "--json")}
    rest = [a for a in rest if a not in flags]
    options = {}
    for name in ("--days", "--out", "--note"):
        if name in rest and rest.index(name) + 1 < len(rest):
            i = rest.index(name)
            options[name] = rest[i + 1]
            del rest[i:i + 2]
    if command == "from" and len(rest) == 1:
        days = options.get("--days", "14")
        if not days.isdigit() or not 0 < int(days) <= 3650:
            print("--days takes a number from 1 to 3650.")
            return 2
        return cmd_from(Path(rest[0]), int(days), "--dry-run" in flags, "--json" in flags)
    if command == "try" and len(rest) == 1:
        return cmd_try(rest[0])
    if command == "links" and len(rest) <= 1:
        return cmd_links(rest[0] if rest else None)
    if command == "view" and not rest and "--out" in options:
        return cmd_view(Path(options["--out"]), options.get("--note", ""))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
