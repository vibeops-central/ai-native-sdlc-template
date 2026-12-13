# Spec: 0001-greet

Status: draft
<!-- draft -> approved (a human sets this here AND in intent.md; if sdlc.toml turns the lock on, they also run `python scripts/gate.py lock 0001-greet`) -> done -->

## Behaviour
`greet(name: string): string` returns `"Hello, <name>!"`, with surrounding spaces removed
from the name.

## Edge cases
- An empty name, or one made only of spaces, throws an `Error`.
- Inner spaces are kept: `"Ada Lovelace"` stays as it is.

## Acceptance tests
Each one maps to a test in `tests/acceptance/0001-greet/greet.test.ts`.

| # | Given / when / then | Test |
|---|---|---|
| 1 | Given "Ada", greet returns "Hello, Ada!" | `greets by name` |
| 2 | Given "  Ada  ", the spaces are trimmed | `trims spaces` |
| 3 | Given "Ada Lovelace", inner spaces are kept | `keeps inner spaces` |
| 4 | Given "" or "   ", greet throws | `rejects blank names` |

## Open questions
None.
