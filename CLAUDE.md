# scarve (repo: sample-carver)

Turns recordings made by scatch (github.com/QC84/sample-catcher) into a clean
library of tagged samples that are easy to find again. Keyboard only, in the
terminal. Python 3.11+, Linux with PipeWire. See README.md for usage.

**State:** only the repo setup exists. Points marked *(planned)* were agreed in
the design but aren't coded yet; remove the mark in the PR that adds them.

## Dev setup

```sh
pipx install --force --editable .   # once: the `scarve` command then runs this folder's code
make check                          # ruff + pytest, in .venv; no sound card needed
.venv/bin/pytest -q tests/test_cli.py   # one file
```

- Reinstall only if `pyproject.toml` changed.
- CI runs the same lint and tests on Python 3.11 and 3.13 (Debian 13's version).
- Tests use generated audio and a fake `pacat` *(planned)*. A green run says
  nothing about real sound: playback changes need checking by ear.

## Decisions to keep

Ask before changing one.

- **Very targeted, not all-purpose.** It marks, loops, saves and tags. Left out
  on purpose: GUI, WAV export, zero-crossing snapping, volume normalising,
  tempo and key detection.
- **Speed is the point.** Count the keystrokes of any change to the main path.
- *(planned)* **Play with `pacat`**, from the same Debian package as scatch's `parec`.
- *(planned)* **What you hear is what is saved**: the loop includes the fade
  (1 ms in, 5 ms out, on by default, can be turned off).
- *(planned)* **Never modify the recording, never overwrite a file**, never leave
  a half-written one.
- *(planned)* **Save 24-bit FLAC at the recording's sample rate.** Tags go in the
  FLAC metadata and in the filename.
- *(planned)* **No `Shift`+arrow keys**: Konsole uses them to switch tabs.

## Messages

What users see is in plain words, with no internal tool names.

## "Try to break it" ideas

Pick the ones that fit the change:

- Ctrl+C, Ctrl+Z or closing the terminal at any moment; resize it to very small.
- *(planned)* A file that is missing, empty, cut short, mono, or not audio.
- *(planned)* Unplug the headphones or restart PipeWire during a loop.
- *(planned)* Save to a read-only folder, a full disk, or over an existing name.
- *(planned)* Names and tags with spaces, accents, `/` or emoji.

## Quentin's test machine

Debian 13, KDE Plasma on Wayland. Its `gh` is old: `gh pr view N` fails, so use
`gh pr view N --json title,state,body`.
