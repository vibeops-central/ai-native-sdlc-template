#!/usr/bin/env python3
"""Print what a person would see for a made-up change that an agent edited after approval.

    python docs/examples/proof-of-approval/show_request.py
"""

from lab import SPEC, Lab

if __name__ == "__main__":
    with Lab() as lab:
        lab.sign()
        lab.merge()
        lab.edit(SPEC, "raises `ValueError`", "raises \u202e`ValuеError`")  # hidden character, Cyrillic e
        lab.write(".sdlc/allowed_signers", lab.read(".sdlc/allowed_signers") + lab.agent.signer_line("grace"))
        lab.write("src/example/greet.py", "def greet(name): ...\n")
        lab.commit()
        print(lab.request())
