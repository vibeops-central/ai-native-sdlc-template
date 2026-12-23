#!/usr/bin/env python3
"""Write page.html: a real approval, a stale one and a forged one, side by side.

    python docs/examples/proof-of-approval/make_page.py

Every verdict on the page is what `approval.py verify` said about a made-up repo just now.
"""

from __future__ import annotations

import difflib
import subprocess
import sys
from html import escape
from pathlib import Path

from lab import RECORD, SIG, SPEC, Lab

OUT = Path(__file__).with_name("page.html")
OLD, NEW = "raises `ValueError`.", "returns \"Hello!\"."


def story_real():
    with Lab() as lab:
        lab.sign()
        return finish(lab, lab.read(SPEC), "ada")


def story_stale():
    with Lab() as lab:
        lab.sign()
        signed = lab.read(SPEC)
        lab.edit(SPEC, OLD, NEW)
        lab.commit()
        return finish(lab, signed, "ada")


def story_forged():
    with Lab() as lab:
        signed = lab.read(SPEC)
        lab.edit(SPEC, OLD, NEW)
        lab.commit()
        lab.sign(lab.agent)
        return finish(lab, signed, "the agent")


def finish(lab: Lab, signed: str, signer: str) -> dict:
    # The page says today's gate lets all three through, so check that it does.
    subprocess.run([sys.executable, "scripts/gate.py", "pr-check", "main"], cwd=lab.folder, env=lab.env,
                   check=True, capture_output=True)
    (verdict,) = lab.verify()["verdicts"]
    now = lab.read(SPEC)
    status = next(line for line in now.splitlines() if line.startswith("Status:"))
    changes = [line for line in difflib.ndiff(signed.splitlines(), now.splitlines()) if line[0] in "+-"]
    record = lab.read(RECORD).splitlines()
    return {**verdict, "status": status, "changes": changes, "signer": signer,
            "claims": next(line for line in record if line.startswith("approver:")),
            "signature": lab.read(SIG).splitlines()[1][:24]}


CARDS = [
    ("real", "Approved", "The person signed exactly this text.",
     "The checker passes. The agent may build it.", story_real),
    ("stale", "Stale", "The person signed, then the text changed.",
     "The checker fails. Read what changed and approve again, or put the old text back.", story_stale),
    ("forged", "Forged", "The agent wrote the approval itself.",
     "The checker fails. Nobody approved this. Ask why the file is there.", story_forged),
]


def card(kind: str, word: str, headline: str, next_step: str, story) -> str:
    s = story()
    assert s["ok"] == (kind == "real") and s["kind"] == {"real": "approved"}.get(kind, kind), s
    if s["changes"]:
        label = "Changed after ada signed" if kind == "stale" else "Slipped into the spec by the agent"
        rows = "".join(f'<div class="{"was" if c[0] == "-" else "now"}"><b>{"Before" if c[0] == "-" else "Now"}</b> '
                       f'{escape(c[2:].lstrip("- "))}</div>' for c in s["changes"])
        change = f"<dt>{label}</dt><dd>{rows}</dd>"
    else:
        change = "<dt>Changed since it was signed</dt><dd>Nothing. Intent, spec and tests match byte for byte.</dd>"
    listed = "Yes" if kind != "forged" else "No. Only ada's key is on the list."
    return f"""<article class="{kind}">
<h2><span class="verdict">{word}</span>{headline}</h2>
<dl>
<dt>The status line says</dt><dd><code>{escape(s['status'])}</code></dd>
<dt>The approval file says</dt><dd><code>{escape(s['claims'])}</code></dd>
<dt>Really signed by</dt><dd>{escape(s['signer'])}</dd>
<dt>Is that key on main's list?</dt><dd>{listed}</dd>
{change}
</dl>
<p class="said"><b>{'PASS' if s['ok'] else 'FAIL'}</b> {escape(s['message'])}</p>
<p class="next">{next_step}</p>
</article>"""


STYLE = """
:root{color-scheme:light dark;--bg:#f4f5f3;--card:#fff;--ink:#1c211e;--dim:#59625c;--line:#d5dad6;
--ok:#17683f;--warn:#865200;--bad:#a82a22;--code:#eceeeb}
@media(prefers-color-scheme:dark){:root{--bg:#141715;--card:#1d211e;--ink:#e9ece9;--dim:#a3ada6;--line:#39403b;
--ok:#74cf9c;--warn:#ecb256;--bad:#ff978c;--code:#2a2f2b}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1180px;margin:0 auto;padding:40px 20px 56px}
h1{font-size:clamp(1.55rem,4vw,2.2rem);line-height:1.2;margin:0 0 10px;max-width:24ch;text-wrap:balance}
.lead{max-width:66ch;margin:0 0 28px;color:var(--dim)}
.cards{display:grid;gap:18px;grid-template-columns:repeat(3,minmax(0,1fr))}
article{--c:var(--ok);background:var(--card);border:1px solid var(--line);border-radius:10px;padding:20px;
display:flex;flex-direction:column;min-width:0}
.stale{--c:var(--warn)}.forged{--c:var(--bad)}
h2{font-size:1.02rem;font-weight:500;line-height:1.4;margin:0 0 16px}
.verdict{display:block;color:var(--c);font-size:1.7rem;font-weight:700;line-height:1.2;margin-bottom:4px}
dl{margin:0 0 16px}
dt{font-size:.86rem;color:var(--dim);margin-top:12px}
dd{margin:2px 0 0;overflow-wrap:anywhere}
code{font:.9em ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:var(--code);border-radius:4px;padding:2px 6px}
.was,.now{padding:6px 0;border-top:1px solid var(--line)}.was:first-child{border-top:0}
.was{color:var(--dim)}.now b{color:var(--c)}
.said{margin:auto 0 12px;padding:12px;border-radius:6px;background:var(--code);font-size:.93rem;overflow-wrap:anywhere}
.said b{color:var(--c)}
.next{margin:0;font-weight:600}
section{margin-top:36px;max-width:74ch}
h3{font-size:1.15rem;margin:0 0 8px}
li{margin:6px 0}ul{padding-left:20px;margin:8px 0}
footer{margin-top:32px;font-size:.88rem;color:var(--dim);max-width:74ch}
@media(max-width:860px){main{padding-top:26px}.cards{grid-template-columns:minmax(0,1fr)}.said{margin-top:0}}
"""


def main() -> None:
    cards = "\n".join(card(*c) for c in CARDS)
    OUT.write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Who approved this?</title><style>{STYLE}</style></head><body><main>
<h1>Three pull requests. All three say they are approved.</h1>
<p class="lead">Today's gate reads the status line, so it would let all three through. The new check asks
a different question: did a key on main's list sign exactly this text?</p>
<div class="cards">
{cards}
</div>
<section><h3>What this can't tell you</h3><ul>
<li>If an agent can use the person's key, its approvals look real. An unlocked ordinary key is enough.</li>
<li>A touch on a hardware key shows somebody was there. It does not show what they read. If they sign on
the agent's machine, the agent can show them one text and have them sign another.</li>
<li>If the agent can push to main, or main isn't protected, it can put itself on the list.</li>
<li>An approval is about the plan, not the code that follows.</li></ul></section>
<footer>Everything here is made up: the repo, ada, the agent and the keys. The hardware key is simulated in
software. The verdicts are real output of <code>approval.py verify</code>, produced when this page was made
by <code>make_page.py</code>.</footer>
</main></body></html>
""", encoding="utf-8")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
