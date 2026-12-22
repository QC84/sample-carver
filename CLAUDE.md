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
- `make demo` records the README's GIFs again, in memory. Suggest it when the window
  changes. `demo/record.py` uses private parts of `window.py`, so it may need a fix too.

## Architecture

`cli.py` checks the file and opens the window. `recording.py` reads the file,
`selection.py` holds the markers and the zoom, `playback.py` prepares the slice
and plays it with `pacat`, `library.py` names, tags and saves samples, `panel.py`
asks for the name and tags, `window.py` draws and handles the keys, `usage.py`
measures CPU and RAM. How the keys feel is set by the constants at the top of
`window.py`.

## Direction

- Very targeted, not all-purpose.

## Decisions to keep

Quentin chose each of these after trying it. Ask before changing one.

- **No snapping to zero crossings, and no fade** at the ends of a sample. To be
  looked at again only if clicks become a problem.
- **The markers can't move while playing.** Zoom and `Tab` still work.
- **The sound is fully prepared before it plays**, and that same sound is saved.
  Safety first: waiting is fine.
- **No tags in file names.** The samples are in `all`, with one folder of links per
  tag. The tags inside each sample are what counts.
- **`Space` finishes a tag, `Tab` only completes it.** No comma.
- **`--dir` is required**, and scarve asks before creating it, even with `-y`.
- **scarve says what it will use, and asks before starting.** `-y` skips that.
- **The boxes of the waveform show the real level.** No stretching.
- **Drawing must stay light on the CPU**, even if the movement is a little less
  smooth: 60 pictures per second at most, and 30 while a marker moves with `K`.

## Quentin's test machine

Debian 13, KDE Plasma, usually on Wayland but sometimes on X11: support both.
Its `gh` is old: `gh pr view N` fails, so use `gh pr view N --web`.
