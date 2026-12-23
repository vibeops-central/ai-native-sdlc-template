"""Made-up sample repositories with one seeded incident each, and a scorer.

Everything here is invented: the shop, the people, the orders and the incidents. The Python
stack traces are real in one sense only: each comes from running the broken sample code.

    python tests/sdlc/incident_samples.py score            build all sets and score them
    python tests/sdlc/incident_samples.py demo <new-dir>   build one repo to look at

A case knows which commit truly caused its incident (or that none did). scripts/incident.py
never sees that answer.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parents[2]
UNSURE = "can't tell"
T0 = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)  # every incident starts here

BASE = {
    "README.md": "# Sample shop\n\nMade-up code for testing incident.py.\n",
    "src/shop/__init__.py": "",
    "src/shop/rates.py": '''\
"""Exchange rates to rand (made up)."""

RATES = {
    "ZAR": 1.0,
    "USD": 18.0,
    "EUR": 20.0,
}


def get_rate(code):
    return RATES[code.upper()]


def known_codes():
    return sorted(RATES)
''',
    "src/shop/orders.py": '''\
"""Reading orders."""

import json


def format_ref(number):
    return f"ORD-{int(number):06d}"


def order_row(order):
    return {
        "ref": format_ref(order["id"]),
        "amount": order["amount"],
        "currency": order.get("currency", "ZAR"),
        "note": order.get("note", ""),
    }


def load_order(raw):
    data = json.loads(raw) if isinstance(raw, str) else raw
    return order_row(data)


def line_total(order):
    return sum(item["price"] * item["qty"] for item in order["items"])
''',
    "src/shop/invoice.py": '''\
"""Invoices."""

from shop import orders, rates


def in_rand(amount, code):
    return round(amount * rates.get_rate(code), 2)


def invoice_total(order):
    total = in_rand(order["amount"], order.get("currency", "ZAR"))
    return total


def make_invoice(raw):
    row = orders.load_order(raw)
    total = in_rand(row["amount"], row["currency"])
    return f"{row['ref']}: R{total:.2f}"


def basket_total(order):
    subtotal = orders.line_total(order)
    vat = subtotal * 0.15
    return round(subtotal + vat, 2)
''',
    "src/shop/payments.py": '''\
"""Talking to the payment provider."""

import json
import urllib.request

GATEWAY = "https://pay.example.invalid/charge"


def charge(order, timeout=20):
    body = json.dumps(order).encode()
    request = urllib.request.Request(GATEWAY, data=body)
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return json.load(reply)
''',
    "src/shop/routes.py": '''\
"""Which function answers which path."""

ROUTES = {
    "/checkout": "shop.payments.charge",
    "/invoice": "shop.invoice.make_invoice",
    "/reports/daily": "shop.reports.daily_report",
}
''',
    "src/shop/reports.py": '''\
"""Reports."""

from shop import orders


def parse_amount(text):
    clean = text.strip().replace(" ", "").replace(",", ".")
    return float(clean)


def daily_report(rows):
    total = 0.0
    for row in rows:
        total += parse_amount(row["amount"])
    return {"rows": len(rows), "total": round(total, 2)}


def report_line(number, amount):
    ref = orders.format_ref(number)
    return f"{ref}  {amount}"
''',
    "src/shop/settings.py": '''\
"""Settings from config/app.json."""

import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "config" / "app.json"


class SettingError(Exception):
    pass


def setting(name):
    values = json.loads(CONFIG.read_text())
    if name not in values:
        raise SettingError(f"missing setting '{name}'")
    return values[name]


def payments_url():
    return setting("payments_url")
''',
    "src/shop/store.py": '''\
"""The order table."""

import sqlite3
from pathlib import Path

SCHEMA = Path(__file__).resolve().parents[2] / "db" / "schema.sql"


def connect():
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA.read_text())
    return db


def orders_for(db, customer):
    query = "SELECT id, amount FROM orders WHERE customer_ref = ?"
    return db.execute(query, (customer,)).fetchall()
''',
    "src/shop/export.py": '''\
"""Writing the nightly export."""


def rows_to_csv(rows):
    lines = ["ref,amount"]
    lines += [f"{r['ref']},{r['amount']}" for r in rows]
    return "\\n".join(lines) + "\\n"


def write_export(path, rows):
    text = rows_to_csv(rows)
    with open(path, "w") as out:
        out.write(text)
    return len(rows)
''',
    "config/app.json": '''\
{
  "payments_url": "https://pay.example.invalid",
  "currency": "ZAR",
  "page_size": 50
}
''',
    "db/schema.sql": '''\
CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  customer_ref TEXT NOT NULL,
  amount REAL NOT NULL
);
''',
    "web/cart.js": '''\
// The cart on the page.

function priceLabel(item) {
  const amount = item.price;
  return "R" + amount.toFixed(2);
}

function cartTotal(items) {
  return items.reduce((sum, item) => sum + item.price * item.qty, 0);
}

function renderCart(items) {
  return items.map((item) => item.name + " " + priceLabel(item)).join("\\n");
}

module.exports = { priceLabel, cartTotal, renderCart };
''',
}


class Sample:
    """A throwaway git repo with fixed dates."""

    def __init__(self, root: Path):
        self.root = root
        self.count = 0
        root.mkdir(parents=True, exist_ok=True)
        for rel in ("scripts/gate.py", "scripts/incident.py"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, root / rel)
        shutil.copytree(REPO / "docs" / "templates", root / "docs" / "templates")
        for rel, text in BASE.items():
            self.write(rel, text)
        self.write(".gitignore", "__pycache__/\n*.pyc\n.pytest_cache/\n")
        self.git("init", "-q", "-b", "main")
        self.commit("Start the sample shop", T0 - timedelta(days=120))

    def git(self, *args: str, when: datetime | None = None) -> str:
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
               "GIT_AUTHOR_NAME": "Sample Author", "GIT_AUTHOR_EMAIL": "author@example.invalid",
               "GIT_COMMITTER_NAME": "Sample Author", "GIT_COMMITTER_EMAIL": "author@example.invalid"}
        if when:
            env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when.isoformat()
        p = subprocess.run(["git", *args], cwd=self.root, env=env, capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(f"git {args}: {p.stderr}")
        return p.stdout.strip()

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def read(self, rel: str) -> str:
        return (self.root / rel).read_text(encoding="utf-8")

    def swap(self, rel: str, old: str, new: str) -> None:
        text = self.read(rel)
        assert text.count(old) == 1, f"{rel}: expected one {old!r}, found {text.count(old)}"
        self.write(rel, text.replace(old, new))

    def commit(self, message: str, when: datetime) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, when=when)
        return self.git("rev-parse", "HEAD")

    def branch(self, slug: str, commits: list[tuple[str, Callable[[], None], datetime]],
               merged: datetime, why: str = "A made-up change.") -> list[str]:
        """One change: a folder in changes/, one commit per step, and a merge into main."""
        self.count += 1
        name = f"{self.count:04d}-{slug}"
        self.git("switch", "-q", "-c", f"change/{name}")
        shas = []
        for i, (message, edit, when) in enumerate(commits):
            if i == 0:
                self.write(f"changes/{name}/intent.md",
                           f"# Intent: {name}\n\nStatus: done\n**Owner (human):** @sample-owner\n\n"
                           f"## Problem\n{why}\n")
                self.write(f"changes/{name}/spec.md", f"# Spec: {name}\n\nStatus: done\nRisk: routine\n")
                self.write(f"changes/{name}/plan.md", f"# Plan: {name}\n")
                self.write(f"tests/acceptance/{name}/test_sample.py", "def test_ok():\n    assert True\n")
            edit()
            shas.append(self.commit(message, when))
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", f"Merge change/{name}", f"change/{name}", when=merged)
        return shas

    def change(self, slug: str, message: str, edit: Callable[[], None], before: timedelta) -> str:
        """The common case: one commit, merged an hour later. `before` is the merge's lead on T0."""
        merged = T0 - before
        return self.branch(slug, [(message, edit, merged - timedelta(hours=1))], merged)[0]

    # --- incidents ---------------------------------------------------------------------

    def run(self, code: str) -> list[str]:
        """Run Python against the sample; return its real traceback, with server-style paths."""
        p = subprocess.run([sys.executable, "-B", "-c", code], cwd=self.root, text=True, capture_output=True,
                           env={"PYTHONPATH": str(self.root / "src"), "PATH": os.environ.get("PATH", "")})
        assert p.returncode != 0 and "Traceback" in p.stderr, f"expected a crash:\n{p.stdout}{p.stderr}"
        text = p.stderr.replace(str(self.root.resolve()), "/srv/app").replace(str(self.root), "/srv/app")
        text = re.sub(r'File "[^"]*/(lib/python3[^"]*)"', r'File "/usr/\1"', text)
        lines = text.rstrip().splitlines()
        # The line that started the crash is ours, and it would give the input away. Production
        # shows a web framework there instead.
        out, skip = [], False
        for l in lines:
            if 'File "<string>"' in l:
                if out[-1].startswith("Traceback"):
                    out += ['  File "/usr/lib/python3/site-packages/web/app.py", line 88, in handle',
                            "    return view(request)"]
                skip = True
            elif not (skip and l.startswith("    ")):
                skip = False
                out.append(l)
        return out

    def line_of(self, rel: str, needle: str) -> int:
        return next(i for i, l in enumerate(self.read(rel).splitlines(), 1) if needle in l)


def at(minutes: float = 0) -> str:
    return (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(trace: list[str], *before: str, after: tuple[str, ...] = ()) -> str:
    return "\n".join([f"{at(-3)} INFO  web started request", *before, f"{at()} ERROR web request failed",
                      *trace, *after, f"{at(1)} INFO  web still serving"]) + "\n"


# --- everyday changes, so the real cause has company ------------------------------------

def routine(s: Sample, *names: str) -> None:
    steps = {
        "weekly": (12, "Add a weekly report", lambda: s.write(
            "src/shop/reports.py", s.read("src/shop/reports.py")
            + "\n\ndef weekly_report(days):\n    return [daily_report(rows) for rows in days]\n")),
        "cart": (9, "Say Basket, not Cart", lambda: s.swap(
            "web/cart.js", "// The cart on the page.", "// The basket on the page.")),
        "note": (6, "Show the note on invoices", lambda: s.write(
            "src/shop/invoice.py", s.read("src/shop/invoice.py")
            + "\n\ndef invoice_note(row):\n    return row.get(\"note\") or \"No note\"\n")),
        "pound": (3, "Add the pound", lambda: s.swap(
            "src/shop/rates.py", '    "EUR": 20.0,\n', '    "EUR": 20.0,\n    "GBP": 23.0,\n')),
        "count": (0.8, "Count orders", lambda: s.write(
            "src/shop/store.py", s.read("src/shop/store.py")
            + "\n\ndef count_orders(db):\n    return db.execute(\"SELECT COUNT(*) FROM orders\").fetchone()[0]\n")),
    }
    for name in names:
        days, message, edit = steps[name]
        s.change(name, message, edit, timedelta(days=days))


@dataclass
class Case:
    key: str
    title: str
    build: Callable[[Sample], tuple[str | None, str, str]]  # -> (true cause or None, file name, text)
    tags: tuple[str, ...] = field(default=())


# --- the 12 seeded incidents ------------------------------------------------------------

def direct(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("discounts", "Take the discount off invoices", lambda: s.swap(
        "src/shop/invoice.py", "    return total\n",
        '    return round(total * (1 - order["discount"] / 100), 2)\n'), timedelta(hours=2))
    order = {"id": 7, "amount": 120.0, "currency": "ZAR", "email": "thandi@example.com"}
    trace = s.run(f"from shop.invoice import invoice_total\ninvoice_total({order!r})")
    return sha, "invoice.log", log(trace, f"{at(-1)} INFO  web payload={json.dumps(order)}",
                                   after=(f"{at(0.5)} WARN  web 41 customers affected so far",))


def producer(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("slim-rows", "Drop fields nobody uses from order rows", lambda: s.swap(
        "src/shop/orders.py", '        "currency": order.get("currency", "ZAR"),\n', ""), timedelta(hours=26))
    routine(s, "count")
    order = {"id": 81, "amount": 99.5, "currency": "USD"}
    trace = s.run(f"from shop.invoice import make_invoice\nmake_invoice({json.dumps(order)!r})")
    return sha, "currency.log", log(trace, f"{at(-1)} INFO  web payload={json.dumps(order)}")


def obvious_is_wrong(s):
    routine(s, "weekly", "cart", "note")
    sha = s.change("soft-rates", "Don't crash the rates page on unknown codes", lambda: s.swap(
        "src/shop/rates.py", "    return RATES[code.upper()]", "    return RATES.get(code)"), timedelta(hours=50))
    s.change("tidy", "Format the invoice module", lambda: s.swap(
        "src/shop/invoice.py", "    return round(amount * rates.get_rate(code), 2)",
        "    return round(\n        amount * rates.get_rate(code),\n        2,\n    )"), timedelta(hours=1))
    order = {"id": 9, "amount": 10.0, "currency": "usd"}
    trace = s.run(f"from shop.invoice import invoice_total\ninvoice_total({order!r})")
    return sha, "lower-case.log", log(trace, f"{at(-1)} INFO  web payload={json.dumps(order)}")


def late_merge(s):
    routine(s, "weekly", "cart", "note")

    def edit():
        s.swap("src/shop/reports.py", '.replace(" ", "").replace(",", ".")', '.replace(" ", "")')
    sha = s.branch("plain-amounts", [("Simplify amount parsing", edit, T0 - timedelta(days=20))],
                   T0 - timedelta(minutes=90))[0]
    trace = s.run("from shop.reports import daily_report\n"
                  "daily_report([{'amount': '10.00'}, {'amount': '12,50'}])")
    return sha, "report.log", log(trace)


def javascript(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("price-objects", "Read the price from the new price object", lambda: s.swap(
        "web/cart.js", "  const amount = item.price;", "  const amount = item.price.amount;"), timedelta(hours=5))
    n = s.line_of("web/cart.js", "item.price.amount")
    m = s.line_of("web/cart.js", "items.map(")
    trace = ["TypeError: Cannot read properties of undefined (reading 'amount')",
             f"    at priceLabel (/srv/app/web/cart.js:{n}:29)",
             f"    at /srv/app/web/cart.js:{m}:44", "    at Array.map (<anonymous>)",
             f"    at renderCart (/srv/app/web/cart.js:{m}:16)"]
    return sha, "cart.log", log(trace)


def alert(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("fail-fast", "Give up on slow payments sooner", lambda: s.swap(
        "src/shop/payments.py", "timeout=20", "timeout=2"), timedelta(hours=4))
    body = {"alert": "HighErrorRate", "service": "checkout", "startsAt": at(), "severity": "page",
            "labels": {"route": "/checkout", "status": "504"},
            "summary": "14% of requests fail on /checkout",
            "sample_error": "payment call gave up, timeout=2", "affected_users": 230}
    return sha, "alert.json", json.dumps(body, indent=2) + "\n"


def exported_issue(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("ref-names", "Rename format_ref to make_ref", lambda: (
        s.swap("src/shop/orders.py", "def format_ref(number):", "def make_ref(number):"),
        s.swap("src/shop/orders.py", 'format_ref(order["id"])', 'make_ref(order["id"])')), timedelta(hours=20))
    trace = s.run("from shop.reports import report_line\nreport_line(31, '10.00')")
    text = "\n".join([
        "# Reports page is broken", "", "Opened by Thandi Example (thandi@example.com, +27 82 555 0199)", "",
        f"Since {at()} the reports page shows an error for everyone in finance, about 12 users.", "",
        "```", *trace, "```", "", "Please fix it before month end."])
    return sha, "issue-88.md", text + "\n"


def provider_down(s):
    routine(s, "weekly", "cart", "note", "pound", "count")
    trace = s.run("import urllib.request, urllib.error\n"
                  "def refuse(*a, **k):\n"
                  "    raise urllib.error.URLError(ConnectionRefusedError(111, 'Connection refused'))\n"
                  "urllib.request.urlopen = refuse\n"
                  "from shop.payments import charge\ncharge({'id': 5, 'amount': 20.0})")
    return None, "refused.log", log(trace)


def disk_full(s):
    routine(s, "weekly", "cart", "note", "pound")
    s.change("export-header", "Name the amount column", lambda: s.swap(
        "src/shop/export.py", 'lines = ["ref,amount"]', 'lines = ["ref,amount_zar"]'), timedelta(hours=3))
    trace = s.run("import builtins, errno\nfrom shop import export\n"
                  "class Full:\n"
                  "    def __enter__(self): return self\n"
                  "    def __exit__(self, *a): return False\n"
                  "    def write(self, text): raise OSError(errno.ENOSPC, 'No space left on device')\n"
                  "builtins.open = lambda *a, **k: Full()\n"
                  "export.write_export('/data/out.csv', [{'ref': 'a', 'amount': 1}])")
    return None, "export.log", log(trace)


def config_key(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("tidy-config", "Shorter config names", lambda: s.swap(
        "config/app.json", '"payments_url"', '"pay_url"'), timedelta(hours=7))
    text = "\n".join([f"{at(-2)} INFO  web boot", f"{at()} ERROR web shop.settings.SettingError: "
                      "missing setting 'payments_url'", f"{at(1)} ERROR web shop.settings.SettingError: "
                      "missing setting 'payments_url'"])
    # A second fix is already on main by the time someone files the incident.
    s.change("log-more", "Log the boot", lambda: s.swap(
        "src/shop/settings.py", '"""Settings from config/app.json."""',
        '"""Settings from config/app.json."""\n\n# Boot reads this first.'), timedelta(hours=-2))
    return sha, "boot.log", text + "\n"


def column_renamed(s):
    routine(s, "weekly", "cart", "note", "count")
    sha = s.change("customer-ids", "Call the customer column customer_id", lambda: s.swap(
        "db/schema.sql", "customer_ref TEXT", "customer_id TEXT"), timedelta(hours=15))
    trace = s.run("from shop import store\nstore.orders_for(store.connect(), 'c-1')")
    return sha, "orders.log", log(trace)


def two_suspects(s):
    routine(s, "weekly", "cart", "pound")

    def exact():
        s.swap("src/shop/orders.py", "import json\n", "import json\nfrom decimal import Decimal\n")
        s.swap("src/shop/orders.py", 'sum(item["price"] * item["qty"] for',
               'sum(Decimal(str(item["price"])) * item["qty"] for')

    def comment():
        s.swap("src/shop/invoice.py", "    return round(subtotal + vat, 2)",
               '    shipping = order.get("shipping", 0)\n    return round(subtotal + vat + shipping, 2)')
    shas = s.branch("exact-totals", [("Add up lines exactly", exact, T0 - timedelta(hours=9)),
                                     ("Add shipping to the basket", comment, T0 - timedelta(hours=8))],
                    T0 - timedelta(hours=6))
    basket = {"items": [{"price": 9.99, "qty": 3}]}
    trace = s.run(f"from shop.invoice import basket_total\nbasket_total({basket!r})")
    return shas[0], "basket.log", log(trace, f"{at(-1)} INFO  web payload={json.dumps(basket)}")


FIRST_SET = [
    Case("direct", "The failing line was changed two hours earlier", direct, ("demo",)),
    Case("producer", "A field was dropped in another file", producer),
    Case("obvious-wrong", "The last commit on the failing line only reformatted it", obvious_is_wrong, ("obvious",)),
    Case("late-merge", "Written 20 days ago, merged 90 minutes before", late_merge),
    Case("javascript", "A JavaScript stack trace", javascript),
    Case("alert", "An alert with no stack trace", alert),
    Case("issue", "An exported issue with personal details", exported_issue),
    Case("provider-down", "The payment provider refused connections", provider_down, ("outside",)),
    Case("disk-full", "The disk filled up, just after someone edited that file", disk_full, ("outside",)),
    Case("config-key", "A config key was renamed, no stack trace", config_key),
    Case("column", "A database column was renamed", column_renamed),
    Case("two-suspects", "Two commits in one merge, one of them guilty", two_suspects),
]


# --- ten harder incidents, written after the rules were frozen ---------------------------

def honest_decoy(s):
    routine(s, "weekly", "cart", "note")
    sha = s.change("text-amounts", "Keep amounts as written", lambda: s.swap(
        "src/shop/orders.py", '"amount": order["amount"],', '"amount": str(order["amount"]),'), timedelta(hours=50))
    s.change("cents", "Round to three places", lambda: s.swap(
        "src/shop/invoice.py", "rates.get_rate(code), 2)", "rates.get_rate(code), 3)"), timedelta(hours=1))
    order = {"id": 81, "amount": 99.5, "currency": "USD"}
    trace = s.run(f"from shop.invoice import make_invoice\nmake_invoice({order!r})")
    return sha, "text.log", log(trace, f"{at(-1)} INFO  web payload={json.dumps(order)}")


def old_bug(s):
    routine(s, "weekly", "cart", "note", "pound", "count")
    trace = s.run("from shop.reports import daily_report\ndaily_report([{'amount': None}])")
    return None, "none.log", log(trace)


def reverted_fix(s):
    old = "    clean = text.strip()"
    new = '    clean = (text or "0").strip()'
    routine(s, "weekly", "cart")
    s.change("empty-amounts", "Read an empty amount as zero", lambda: s.swap(
        "src/shop/reports.py", old, new), timedelta(days=5))
    sha = s.change("revert-empty", "Revert: read an empty amount as zero", lambda: s.swap(
        "src/shop/reports.py", new, old), timedelta(hours=3))
    trace = s.run("from shop.reports import daily_report\ndaily_report([{'amount': None}])")
    return sha, "none-again.log", log(trace)


def slow_page(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("per-row", "Look up each amount on its own", lambda: s.swap(
        "src/shop/store.py", "    return db.execute(query, (customer,)).fetchall()",
        "    ids = [row[0] for row in db.execute(query, (customer,))]\n"
        '    return [db.execute("SELECT id, amount FROM orders WHERE id = ?", (i,)).fetchone() for i in ids]'),
        timedelta(hours=6))
    body = {"alert": "SlowPage", "service": "shop", "startsAt": at(), "summary": "p95 latency is 4.2 s, was 0.3 s"}
    return sha, "slow.json", json.dumps(body) + "\n"


def other_side(s):
    s.change("api", "Serve the basket", lambda: s.write(
        "web/api.js", "function basket(rows) {\n  return rows;\n}\n\nmodule.exports = { basket };\n"), timedelta(days=60))
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("paged-basket", "Send the basket with a page count", lambda: s.swap(
        "web/api.js", "  return rows;", "  return { rows, pages: 1 };"), timedelta(hours=5))
    m = s.line_of("web/cart.js", "items.map(")
    trace = ["TypeError: items.map is not a function", f"    at renderCart (/srv/app/web/cart.js:{m}:16)",
             "    at main (/srv/app/node_modules/web/run.js:10:3)"]
    return sha, "map.log", log(trace)


def config_type(s):
    s.change("page", "Page the reports", lambda: s.write(
        "src/shop/paging.py", "from shop import settings\n\n\ndef first_page(rows):\n"
        '    return rows[:settings.setting("page_size")]\n'), timedelta(days=60))
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("quoted-config", "Quote the config values", lambda: s.swap(
        "config/app.json", '"page_size": 50', '"page_size": "50"'), timedelta(hours=9))
    trace = s.run("from shop.paging import first_page\nfirst_page([1, 2, 3])")
    return sha, "page.log", log(trace)


def library_bump(s):
    s.change("pins", "Pin libraries", lambda: s.write(
        "requirements.txt", "sheetkit==2.4\nwebkit-lite==1.1\n"), timedelta(days=60))
    s.change("sheet", "Read sheets", lambda: s.write(
        "src/shop/sheets.py", "import sheetkit\n\n\ndef read(path):\n    return sheetkit.open_book(path)\n"),
        timedelta(days=59))
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("bump", "Update libraries", lambda: s.swap(
        "requirements.txt", "sheetkit==2.4", "sheetkit==3.0"), timedelta(hours=8))
    trace = ["Traceback (most recent call last):", '  File "/srv/app/src/shop/sheets.py", line 5, in read',
             "    return sheetkit.open_book(path)", "           ^^^^^^^^^^^^^^^^^^",
             "AttributeError: module 'sheetkit' has no attribute 'open_book'"]
    return sha, "sheet.log", log(trace)


def straight_to_main(s):
    s.change("basket", "A basket class", lambda: s.write(
        "src/shop/basket.py", "class Basket:\n    def __init__(self, items):\n        self.items = items\n\n"
        "    def count(self):\n        return sum(i[\"qty\"] for i in self.items)\n\n"
        "    def label(self):\n        return f\"{self.count()} items\"\n"), timedelta(days=60))
    routine(s, "weekly", "cart", "note", "pound")
    s.swap("src/shop/basket.py", "        self.items = items", "        self.lines = items")
    sha = s.commit("Rename items to lines", T0 - timedelta(hours=10))
    trace = s.run("from shop.basket import Basket\nBasket([{'qty': 1}]).label()")
    return sha, "basket-class.log", log(trace)


def expired_certificate(s):
    routine(s, "weekly", "cart", "note", "pound")
    s.change("patience", "Wait a little longer for payments", lambda: s.swap(
        "src/shop/payments.py", "with urllib.request.urlopen(request, timeout=timeout) as reply:",
        "with urllib.request.urlopen(request, timeout=timeout + 5) as reply:"), timedelta(hours=6))
    trace = s.run("import urllib.request, urllib.error\n"
                  "def refuse(*a, **k):\n"
                  "    raise urllib.error.URLError('[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired')\n"
                  "urllib.request.urlopen = refuse\n"
                  "from shop.payments import charge\ncharge({'id': 5, 'amount': 20.0})")
    return None, "certificate.log", log(trace)


def reported_late(s):
    routine(s, "weekly", "cart", "note")
    sha = s.change("tax-field", "Use the tax code on the order", lambda: s.swap(
        "src/shop/invoice.py", "    vat = subtotal * 0.15",
        '    vat = subtotal * {"standard": 0.15, "zero": 0}[order["tax"]]'), timedelta(days=3))
    s.change("basket-shipping", "Add shipping to the basket", lambda: s.swap(
        "src/shop/invoice.py", "    subtotal = orders.line_total(order)\n",
        "    subtotal = orders.line_total(order)\n    subtotal += order.get(\"shipping\", 0)\n"), timedelta(hours=20))
    trace = s.run("from shop.invoice import basket_total\nbasket_total({'items': [{'price': 5, 'qty': 1}], 'tax': 'exempt'})")
    text = "\n".join(["# Exempt customers can't check out", "", f"Filed {at()}. It has been like this for a few days.", "",
                      "```", *trace, "```"])
    return sha, "issue-91.md", text + "\n"


SECOND_SET = [
    Case("honest-decoy", "A later commit really changed the failing line, but harmlessly", honest_decoy),
    Case("old-bug", "An old bug met new data, no recent change to blame", old_bug, ("outside",)),
    Case("reverted-fix", "Someone reverted a fix", reverted_fix),
    Case("slow-page", "A slow page, with no error or route in the alert", slow_page),
    Case("other-side", "The API changed shape, the page crashed", other_side),
    Case("config-type", "A config number became text", config_type),
    Case("library-bump", "A library update removed a function", library_bump),
    Case("straight-to-main", "A class changed, with no merge and no change folder", straight_to_main),
    Case("expired-certificate", "A certificate expired, just after someone edited that line", expired_certificate, ("outside",)),
    Case("reported-late", "Filed days after it began, with a newer edit nearby", reported_late),
]


# --- ten more, written after the first twenty and before the rules changed again. Six have a
# harmless edit in or near the failing line. In four the nearest edit really is the cause. ---

def log_line_added(s):
    routine(s, "weekly", "cart", "note")
    sha = s.change("one-rate-table", "Drop the euro until the bank deal is signed", lambda: s.swap(
        "src/shop/rates.py", '    "EUR": 20.0,\n', ""), timedelta(hours=30))
    s.change("log-rates", "Log each rate lookup", lambda: s.swap(
        "src/shop/rates.py", "def get_rate(code):\n", "def get_rate(code):\n    print('rate lookup')\n"), timedelta(hours=2))
    order = {"id": 12, "amount": 40.0, "currency": "EUR"}
    trace = s.run(f"from shop.invoice import invoice_total\ninvoice_total({order!r})")
    return sha, "euro.log", log(trace, f"{at(-1)} INFO  web payload={json.dumps(order)}")


def words_on_the_line(s):
    routine(s, "weekly", "cart", "pound")
    sha = s.change("short-rows", "Send order rows without the reference", lambda: s.swap(
        "src/shop/orders.py", '        "ref": format_ref(order["id"]),\n', '        "id": order["id"],\n'), timedelta(hours=40))
    s.change("say-zar", "Say ZAR on invoices", lambda: s.swap(
        "src/shop/invoice.py", ": R{total:.2f}", ": ZAR {total:.2f}"), timedelta(hours=3))
    order = {"id": 13, "amount": 41.0}
    trace = s.run(f"from shop.invoice import make_invoice\nmake_invoice({order!r})")
    return sha, "label.log", log(trace, f"{at(-1)} INFO  web payload={json.dumps(order)}")


def renamed_variable(s):
    routine(s, "weekly", "cart", "note", "pound")
    s.change("cleaned", "Clearer name for the cleaned text", lambda: s.write(
        "src/shop/reports.py", s.read("src/shop/reports.py").replace("clean ", "cleaned ").replace("clean.", "cleaned.")
        .replace("(clean)", "(cleaned)")), timedelta(hours=4))
    trace = s.run("from shop.reports import daily_report\ndaily_report([{'amount': 12}])")
    return None, "number.log", log(trace)


def wrong_column(s):
    routine(s, "weekly", "cart", "note", "pound")
    s.change("newest", "Show the newest order", lambda: s.write(
        "src/shop/newest.py", "def newest_amount(rows):\n    rows = sorted(rows)\n    return rows[-1][1]\n"), timedelta(days=60))
    sha = s.change("newest-note", "Show the note of the newest order", lambda: s.swap(
        "src/shop/newest.py", "rows[-1][1]", "rows[-1][2]"), timedelta(hours=5))
    trace = s.run("from shop.newest import newest_amount\nnewest_amount([(1, 10.0), (2, 12.0)])")
    return sha, "newest.log", log(trace)


def text_before_the_sum(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("comma-amounts", "Show amounts with a comma", lambda: s.swap(
        "src/shop/invoice.py", "def in_rand(amount, code):\n", 'def in_rand(amount, code):\n    amount = f"{amount:,.2f}"\n'), timedelta(hours=20))
    order = {"id": 14, "amount": 1200.0, "currency": "USD"}
    trace = s.run(f"from shop.invoice import invoice_total\ninvoice_total({order!r})")
    return sha, "comma.log", log(trace)


def unknown_currency(s):
    routine(s, "weekly", "cart", "note")
    s.change("strict-rates", "Room for a strict mode later", lambda: s.swap(
        "src/shop/rates.py", "def get_rate(code):\n", "def get_rate(code, strict=True):\n    mode = 'strict' if strict else 'loose'\n"), timedelta(hours=6))
    trace = s.run("from shop.invoice import invoice_total\ninvoice_total({'id': 15, 'amount': 5.0, 'currency': 'NOK'})")
    return None, "nok.log", log(trace)


def guard_removed(s):
    s.change("average", "Average order", lambda: s.write(
        "src/shop/average.py", "def average(rows):\n    if not rows:\n        return 0.0\n    total = sum(rows)\n    return total / len(rows)\n"),
        timedelta(days=60))
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("less-code", "Remove a check nobody needs", lambda: s.swap(
        "src/shop/average.py", "    if not rows:\n        return 0.0\n", ""), timedelta(hours=12))
    trace = s.run("from shop.average import average\naverage([])")
    return sha, "average.log", log(trace)


def cart_words(s):
    routine(s, "weekly", "note", "pound")
    sha = s.change("cost-field", "Read the cost, not the price", lambda: s.swap(
        "web/cart.js", "  const amount = item.price;", "  const amount = item.cost;"), timedelta(hours=45))
    s.change("cart-zar", "Say ZAR in the cart", lambda: s.swap(
        "web/cart.js", 'return "R" + amount', 'return "ZAR " + amount'), timedelta(hours=2))
    n, m = s.line_of("web/cart.js", "amount.toFixed"), s.line_of("web/cart.js", "items.map(")
    trace = ["TypeError: Cannot read properties of undefined (reading 'toFixed')",
             f"    at priceLabel (/srv/app/web/cart.js:{n}:26)", f"    at /srv/app/web/cart.js:{m}:44",
             "    at Array.map (<anonymous>)", f"    at renderCart (/srv/app/web/cart.js:{m}:16)"]
    return sha, "cart-label.log", log(trace)


def two_results(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("keep-raw", "Keep the raw order beside the row", lambda: s.swap(
        "src/shop/orders.py", "    return order_row(data)", "    return order_row(data), data"), timedelta(hours=28))
    order = {"id": 16, "amount": 9.0}
    trace = s.run(f"from shop.invoice import make_invoice\nmake_invoice({order!r})")
    return sha, "pair.log", log(trace)


def provider_sends_a_page(s):
    routine(s, "weekly", "cart", "note", "pound")
    s.change("sorted-body", "Send the order with sorted keys", lambda: s.swap(
        "src/shop/payments.py", "json.dumps(order).encode()", "json.dumps(order, sort_keys=True).encode()"), timedelta(hours=7))
    trace = s.run("import io, urllib.request\nurllib.request.urlopen = lambda *a, **k: io.StringIO('<html>Sorry</html>')\n"
                  "from shop.payments import charge\ncharge({'id': 5, 'amount': 20.0})")
    return None, "sorry.log", log(trace)


THIRD_SET = [
    Case("log-line", "A log line was added above the failing line", log_line_added, ("harmless",)),
    Case("words-on-line", "Only the words on the failing line were changed", words_on_the_line, ("harmless",)),
    Case("renamed-variable", "A variable on the failing line was renamed, and new data met an old bug", renamed_variable, ("harmless", "outside")),
    Case("wrong-column", "One number on the failing line was changed, and that broke it", wrong_column),
    Case("text-before-sum", "A new line above turned a number into text", text_before_the_sum),
    Case("unknown-currency", "An unused option was added, and a customer sent a currency we never had", unknown_currency, ("harmless", "outside")),
    Case("guard-removed", "A check was taken out above the failing line", guard_removed),
    Case("cart-words", "Words were changed on a failing line in JavaScript", cart_words, ("harmless",)),
    Case("two-results", "A function began to return two things", two_results),
    Case("provider-page", "The provider sent a web page, just after we sorted our keys", provider_sends_a_page, ("harmless", "outside")),
]


# --- eight more, written after the rules were changed for the third set, and scored once ---

def default_changed(s):
    routine(s, "weekly", "cart", "note")
    sha = s.change("no-default", "Leave the currency empty when it isn't given", lambda: s.swap(
        "src/shop/orders.py", 'order.get("currency", "ZAR")', 'order.get("currency")'), timedelta(hours=36))
    s.change("tax-note", "Name the tax rate", lambda: s.swap(
        "src/shop/invoice.py", "    vat = subtotal * 0.15", "    rate = 0.15\n    vat = subtotal * rate"), timedelta(hours=2))
    trace = s.run("from shop.invoice import make_invoice\nmake_invoice({'id': 21, 'amount': 5.0})")
    return sha, "none-currency.log", log(trace)


def harmless_argument(s):
    routine(s, "weekly", "cart", "pound")
    s.change("three-places", "Round reports to three places", lambda: s.swap(
        "src/shop/reports.py", "round(total, 2)", "round(total, 3)"), timedelta(hours=3))
    trace = s.run("from shop.reports import daily_report\ndaily_report([{'amount': 'free'}])")
    return None, "free.log", log(trace)


def moved_function(s):
    routine(s, "weekly", "cart", "note")
    sha = s.change("codes-module", "Move known_codes to its own file", lambda: (
        s.swap("src/shop/rates.py", "\n\ndef known_codes():\n    return sorted(RATES)\n", ""),
        s.write("src/shop/codes.py", "from shop.rates import RATES\n\n\ndef known_codes():\n    return sorted(RATES)\n")), timedelta(hours=11))
    trace = s.run("from shop import rates\nimport shop.invoice\ndef page():\n    return rates.known_codes()\npage()")
    trace[1:3] = ['  File "/srv/app/bin/codes_page.py", line 4, in page', "    return rates.known_codes()"]
    return sha, "codes.log", log(trace)


def swapped_order(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("code-first", "Put the currency first", lambda: s.swap(
        "src/shop/invoice.py", "def in_rand(amount, code):", "def in_rand(code, amount):"), timedelta(hours=9))
    trace = s.run("from shop.invoice import invoice_total\ninvoice_total({'id': 22, 'amount': 5.0, 'currency': 'USD'})")
    return sha, "swapped.log", log(trace)


def js_new_default(s):
    routine(s, "weekly", "note", "pound")
    s.change("round-total", "Round the cart total", lambda: s.swap(
        "web/cart.js", "item.price * item.qty, 0);", "item.price * item.qty, 0.0);"), timedelta(hours=1))
    m = s.line_of("web/cart.js", "items.reduce(")
    trace = ["TypeError: Cannot read properties of null (reading 'reduce')", f"    at cartTotal (/srv/app/web/cart.js:{m}:16)",
             "    at main (/srv/app/node_modules/web/run.js:10:3)"]
    return None, "reduce.log", log(trace)


def rate_as_text(s):
    routine(s, "weekly", "cart", "note")
    sha = s.change("exact-rates", "Keep rates as text", lambda: s.swap(
        "src/shop/rates.py", '"USD": 18.0', '"USD": "18.0"'), timedelta(hours=16))
    s.change("longer-label", "Say order in full", lambda: s.swap(
        "src/shop/orders.py", 'f"ORD-{int(number):06d}"', 'f"ORDER-{int(number):06d}"'), timedelta(hours=2))
    trace = s.run("from shop.invoice import invoice_total\ninvoice_total({'id': 23, 'amount': 5.0, 'currency': 'USD'})")
    return sha, "text-rate.log", log(trace)


def retry_added(s):
    routine(s, "weekly", "cart", "note", "pound")
    s.change("header", "Tell the provider who we are", lambda: s.swap(
        "src/shop/payments.py", "urllib.request.Request(GATEWAY, data=body)", 'urllib.request.Request(GATEWAY, data=body, headers={"X-Shop": "sample"})'),
        timedelta(hours=5))
    trace = s.run("import io, urllib.request\nurllib.request.urlopen = lambda *a, **k: io.StringIO('')\n"
                  "from shop.payments import charge\ncharge({'id': 5, 'amount': 20.0})")
    return None, "empty-reply.log", log(trace)


def wrong_key(s):
    routine(s, "weekly", "cart", "note", "pound")
    sha = s.change("quantity", "Read the quantity in full", lambda: s.swap(
        "src/shop/orders.py", 'item["price"] * item["qty"]', 'item["price"] * item["quantity"]'), timedelta(hours=18))
    s.change("vat-words", "Explain the tax", lambda: s.swap(
        "src/shop/invoice.py", "    vat = subtotal * 0.15", '    label = "VAT"\n    vat = subtotal * 0.15'), timedelta(hours=1))
    trace = s.run("from shop.invoice import basket_total\nbasket_total({'items': [{'price': 5, 'qty': 1}]})")
    return sha, "quantity.log", log(trace)


FOURTH_SET = [
    Case("default-changed", "A default was taken away in another file", default_changed),
    Case("harmless-argument", "Rounding was changed near a failure that came from new data", harmless_argument, ("harmless", "outside")),
    Case("moved-function", "A function moved to another file", moved_function),
    Case("swapped-order", "Two inputs changed places", swapped_order),
    Case("js-null", "The page got nothing, just after someone edited that line", js_new_default, ("harmless", "outside")),
    Case("rate-as-text", "A number in a table became text", rate_as_text),
    Case("empty-reply", "The provider sent an empty reply, just after we added a header", retry_added, ("harmless", "outside")),
    Case("wrong-key", "A field was renamed on the failing line", wrong_key),
]


# --- scoring ----------------------------------------------------------------------------

def tool(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "scripts/incident.py", *args], cwd=root,
                          capture_output=True, text=True)


def last_blame(s: Sample, text: str) -> str | None:
    """Baseline: whoever last touched the innermost line of ours in the trace."""
    hits = [(m[1], int(m[2])) for m in re.finditer(r'/srv/app/([\w./-]+\.\w+)(?:", line |:)(\d+)', text)]
    if not hits:
        return None
    path, line = hits[0] if ".js" in hits[0][0] else hits[-1]
    try:
        return s.git("blame", "-l", "-s", "-L", f"{line},{line}", "HEAD", "--", path).split()[0].lstrip("^")
    except RuntimeError:
        return None


def last_merge(s: Sample) -> str | None:
    """Baseline: the last commit to reach main before the incident."""
    last = s.git("rev-list", "-1", "--first-parent", f"--before={T0.isoformat()}", "main")
    return s.git("rev-list", "-1", "--parents", last).split()[-1] if s.git("log", "-1", "--format=%P", last).count(" ") else last


def verdict(named: str | None, truth: str | None) -> str:
    if named is None:
        return "right" if truth is None else "can't tell"
    return "right" if named == truth else "wrong"


def score_case(case: Case, root: Path) -> dict:
    s = Sample(root)
    truth, filename, text = case.build(s)
    outside = root.parent / f"{root.name}-{filename}"
    outside.write_text(text, encoding="utf-8")
    p = tool(root, "from", str(outside), "--json")
    if p.returncode:
        raise RuntimeError(f"{case.key}: {p.stdout}{p.stderr}")
    result = json.loads(p.stdout)
    named = result["cause"]["commit"]
    leads = [c["commit"] for c in result["cause"]["suspects"]]
    row = {"case": case.key, "title": case.title, "truth": truth, "named": named,
           "confidence": result["cause"]["confidence"], "result": verdict(named, truth),
           "in_leads": truth in leads if truth else None, "change": result["change"],
           "test": "none", "blame": verdict(last_blame(s, text), truth),
           "last_merge": verdict(last_merge(s), truth)}
    if result["test"]:
        t = tool(root, "try", result["change"])
        row["test"] = "reproduces" if t.returncode == 0 else "does not reproduce"
        if truth and row["test"] == "reproduces":
            s.git("stash", "-q", "-u")
            before = s.git("rev-parse", f"{truth}^")
            s.git("switch", "-q", "--detach", before)
            s.git("checkout", "-q", "stash@{0}^3", "--", f"tests/acceptance/{result['change']}")
            q = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                f"tests/acceptance/{result['change']}"], cwd=root, capture_output=True, text=True)
            row["test"] += ", and passes before the cause" if q.returncode == 0 else ", but also fails before the cause"
    return row


def score(cases: list[Case]) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        with ThreadPoolExecutor(4) as pool:  # each case is its own repo and its own processes
            return list(pool.map(lambda c: score_case(c, Path(tmp) / c.key), cases))


def tally(rows: list[dict], key: str = "result") -> dict[str, int]:
    return {k: sum(r[key] == k for r in rows) for k in ("right", "wrong", "can't tell")}


def table(rows: list[dict]) -> str:
    out = ["| Incident | Named cause | Confidence | Regression test | Blame alone | Last merge |",
           "|---|---|---|---|---|---|"]
    for r in rows:
        result = r["result"]
        if result == "can't tell":
            result += " (cause is in the leads)" if r["in_leads"] else " (cause is not in the leads)"
        if r["truth"] is None and result == "right":
            result = "right (no cause in the repo, said can't tell)"
        out.append(f"| {r['title']} | {result} | {r['confidence']} | {r['test']} | {r['blame']} | {r['last_merge']} |")
    out.append("")
    for label, key in (("incident.py", "result"), ("Blame alone", "blame"), ("Last merge", "last_merge")):
        t = tally(rows, key)
        out.append(f"- {label}: {t['right']} right, {t['wrong']} wrong, {t[UNSURE]} can't tell")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    if argv == ["score"]:
        for name, cases in SETS.items():
            print(f"\n## {name} ({len(cases)} incidents)\n\n{table(score(cases))}")
        return 0
    if len(argv) == 2 and argv[0] == "demo":
        return demo(Path(argv[1]))
    print(__doc__)
    return 2


def demo(root: Path) -> int:
    if root.exists():
        print(f"{root} already exists. Name a new folder.")
        return 2
    s = Sample(root)
    _, filename, text = direct(s)
    s.write(f"incidents/{filename}", text)
    s.write("incidents/invoice-again.log", text.replace("41 customers", "97 customers")
            .replace("2026-11-20T10", "2026-11-20T14"))
    s.write("incidents/refused.log", "\n".join([
        f"{at()} ERROR web payment failed", "Traceback (most recent call last):",
        '  File "/srv/app/src/shop/payments.py", line 12, in charge',
        "    with urllib.request.urlopen(request, timeout=timeout) as reply:",
        "urllib.error.URLError: <urlopen error [Errno 111] Connection refused>"]) + "\n")
    print(f"Made a sample repo at {root}. Next:\n  cd {root}\n"
          "  python scripts/incident.py from incidents/invoice.log\n"
          "  python scripts/incident.py from incidents/invoice-again.log\n"
          "  python scripts/incident.py from incidents/refused.log\n"
          "  python scripts/incident.py view --out loop.html")
    return 0


SETS = {
    "First set, used while building": FIRST_SET,
    "Second set, written after the rules were frozen": SECOND_SET,
    "Third set, harmless edits near the failure": THIRD_SET,
    "Fourth set, written after the rules were changed for the third": FOURTH_SET,
}

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
