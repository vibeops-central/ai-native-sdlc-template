# Intent: 0001-greet

Status: draft
**Owner (human):** @
**Date:** 2026-12-13

> A worked example to try the loop end to end in a TypeScript repo, on a branch you throw
> away. See "Languages" in `docs/sdlc.md`. The Python version is in `docs/examples/greet/`.

## Problem
New users of this template have no small change to practise the loop on.

## Outcome
A `greet(name)` function in `src/greet.ts` that greets a person by name, and refuses names
that are empty or only spaces.

## Out of scope
Translations, titles, anything beyond one function.

## Constraints
No runtime dependencies. Vitest and TypeScript are dev dependencies only.
