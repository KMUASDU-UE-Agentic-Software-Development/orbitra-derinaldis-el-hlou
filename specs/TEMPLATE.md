# Spec: <feature name>

> Copy to `specs/<feature>.md` (NOT in `docs/`: everything in docs/ is indexed by the agent).
> Write it WITH Claude (`/spec`), but you own every line: if you cannot defend a line, delete it.
> A good spec is self-contained: a fresh session can implement it without your conversation.

## 1. Goal
One or two sentences. What problem does this solve, for whom?

## 2. In scope
- ...

## 3. Out of scope (explicitly)
- ...  <- agents love to "helpfully" add things. Say what you do NOT want.

## 4. Interfaces
Endpoints, functions, tools or commands, with inputs, outputs and error cases.

| Interface | Input | Output | Errors |
|-----------|-------|--------|--------|
|           |       |        |        |

## 5. Constraints
- Everything goes through the agent: `ask()` in `orbitra.agent` / `POST /ask`.
- Dependencies allowed (and forbidden):
- Security:
- Cost (model calls, tokens):

## 6. Edge cases
- ...

## 7. Files likely touched
- ...

## 8. Acceptance criteria (how we VERIFY it is done)
Each line is a command or a precise observable behaviour.
- [ ] `pytest` passes, including new tests for: ...
- [ ] `ruff check .` passes
- [ ] ...
