# scarve (repo: sample-carver)

Turns recordings made by scatch (github.com/QC84/sample-catcher) into a clean
library of tagged samples that are easy to find again. Keyboard only, in the
terminal. Python 3.11+, Linux with PipeWire. See README.md for usage.

**This file is a draft that grows with the code.** Only the repo setup exists.
A design decision is written here by the PR that codes it, once Quentin has
tried it, not before.

## Dev setup

```sh
pipx install --force --editable .   # once: the `scarve` command then runs this folder's code
make check                          # ruff + pytest, in .venv; no sound card needed
.venv/bin/pytest -q tests/test_cli.py   # one file
```

- Reinstall only if `pyproject.toml` changed.
- CI runs the same lint and tests on Python 3.11 and 3.13 (Debian 13's version).

## Direction

- Very targeted, not all-purpose.
- Speed is the point: few keystrokes, no mouse.
- What users see is in plain words, with no internal tool names.

## Quentin's test machine

Debian 13, KDE Plasma on Wayland. Its `gh` is old: `gh pr view N` fails, so use
`gh pr view N --json title,state,body`.
