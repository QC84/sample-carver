# scarve (repo: sample-carver)

Turns recordings made by scatch (github.com/QC84/sample-catcher) into a clean
library of tagged samples that are easy to find again. A small window used only
from the keyboard. Python 3.11+, Linux with PipeWire. See README.md for usage.

**This file is a draft that grows with the code.** Finding samples by tag doesn't exist yet.
A design decision is written here by the PR that codes it, once Quentin has
tried it, not before.

## Dev setup

```sh
pipx install --force --editable .   # once: the `scarve` command then runs this folder's code
make check                          # ruff + pytest, in .venv; no screen needed
.venv/bin/pytest -q tests/test_window.py   # one file
```

- Reinstall only if `pyproject.toml` changed.
- CI runs the same lint and tests on Python 3.11 and 3.13 (Debian 13's version).
- Tests send real key events to a window drawn in memory, and use a fake `pacat`.
  Real sound, how smooth it feels, and Wayland or X11 need checking by hand.

## Architecture

`cli.py` checks the file and opens the window. `recording.py` reads the file,
`selection.py` holds the markers and the zoom, `playback.py` prepares the slice
and plays it with `pacat`, `library.py` names, tags and saves samples, `panel.py`
asks for the name and tags, `window.py` draws and handles the keys, `usage.py`
measures CPU and RAM. How the keys feel is set by the constants at the top of
`window.py`.

## Direction

- Very targeted, not all-purpose.

## Quentin's test machine

Debian 13, KDE Plasma, usually on Wayland but sometimes on X11: support both.
Its `gh` is old: `gh pr view N` fails, so use `gh pr view N --web`.
