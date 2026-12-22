# sample-carver (`scarve`)

Turns recordings into a clean library of tagged samples, without touching the
mouse: mark the start and end, listen to the loop, save with a name and tags.

It is the companion of [scatch](https://github.com/QC84/sample-catcher), which
records what your computer is playing.

**Early days:** you can place Start and End, listen, save and tag. Finding
samples by tag comes next.

## Install (Debian 13)

```sh
# libxcb-cursor0 is only used on X11; pulseaudio-utils plays the sound (scatch uses it too)
sudo apt install pipx libxcb-cursor0 pulseaudio-utils
git clone https://github.com/QC84/sample-carver.git
cd sample-carver
pipx install .
pipx ensurepath   # makes sure ~/.local/bin is on your PATH (reopen your terminal)
```

The first install downloads about 100 MB, mostly Qt, which draws the window.

To update, from the `sample-carver` folder:

```sh
git pull
pipx install --force .
```

## Use

```sh
scarve ~/Samples/scatch-20261222-000330.flac --dir ~/Samples/library
```

`--dir` is the folder your samples go to. If it doesn't exist,
scarve asks before creating it, even with `-y`, in case you mistyped it.

scarve first says how much RAM and CPU to expect and asks to continue. Add `-y`
to skip the question. The window shows what it really uses, at the bottom right
(100% CPU means one full core).

A window opens with the waveform and two markers, Start and End. The selected
one is orange. The strip at the top always shows the whole recording, with a
frame around the part you are looking at.

| Key | Action |
|---|---|
| `Tab` | Select the other marker |
| `A` `D` or `←` `→` | Hold to move the selected marker |
| `W` `S` or `↑` `↓` | Tap for one step of zoom around the selected marker, hold to zoom smoothly |
| `K` / `I` | Hold with the keys above to go slower / faster |
| `Space` | Play from Start to End. While playing: stop |
| `Shift`+`Space` | Play from the cursor, the white line where you last stopped |
| `Ctrl`+`Space` | Play the last 2 seconds, once |
| `L` | Turn loop mode on or off, also while playing. The top right corner always says which |
| `Esc` | Stop playing |
| `Enter` | Save the sample: asks for a name and tags |
| `I`+`U` | Put both markers back at the ends: `K` confirms, `Esc` cancels |
| `Ctrl`+`Q` | Quit |

- The further you zoom in, the more slowly the marker moves, so it always
  crosses the window in about 4 seconds.
- Each channel has its own box, left (L) above right (R). The top and bottom edges
  are the loudest level a file can hold: a wave that touches them is at the maximum.
- While you move or zoom, the view follows: Start stays in the first third of the
  window and End in the last third, so you see the sound that matters. Near the
  ends of the recording, or fully zoomed out, the marker can go further.
- While it plays, the markers can't move. Zooming and `Tab` still work.
- scarve prepares the whole slice before playing it, so that nothing can make the
  sound stutter. A long slice takes a few seconds, and is then ready to be played
  again until you move a marker. It goes in a temporary file in `~/.cache/scarve`,
  about 16 MB per minute. You won't see it there: it has no name, so that it
  disappears by itself when scarve quits, even after a crash.
- scatch records what the computer plays, so also what you play in scarve.
- scarve opens FLAC and WAV files, mono or stereo, and never changes them.

### Saving and tags

`Enter` opens a panel with a name already filled in: type to replace it, or press
`Enter` again to save at once.

Each tag sits in its own small box. scarve suggests the tags you have already
used, so that you don't end up with `drum`, `drums` and `Drumz`:

| Key | Action |
|---|---|
| `Space` | Finish the tag you are typing |
| `Tab` | Complete it with the orange suggestion |
| `Backspace` | Nothing typed: remove the last tag |
| `↑` `↓` | Go from the name to the tags and back (`Tab` also goes from the name to the tags) |

A tag is a single word: write `lo-fi`, not `lo fi`. Commas and semicolons are
ignored. After saving, a recap shows the library, the name and the tags until you
press a key. `Enter` only closes it, any other key also does its usual work.

A sample called `dusty break` with the tags `drums` and `lofi` gives:

```
library/all/dusty-break.flac       the sample
library/drums/dusty-break.flac     a link to it
library/lofi/dusty-break.flac      another link
```

The links take no space, and opening one opens the sample. The tags are also
written inside the sample (as genre), with its name (title) and the recording and
position it comes from (comment).

> [!IMPORTANT]
> **Rename or delete samples in `all`, not in a tag's folder.**
>
> - **Deleted or renamed in `all`:** its links in the tag folders are broken until
>   you start scarve again. They are still listed there, but open nothing. At the
>   next start with the same `--dir`, scarve removes them. For a renamed sample, it
>   also makes new ones.
> - **Deleted in a tag's folder:** only the link is gone. The sample is still in
>   `all`, and the link comes back at the next start, because the tag is still
>   inside the sample.
> - **Tags changed inside the sample, with another program:** the links follow at
>   the next start. scarve never removes a real file from a tag's folder.

Samples are 24-bit FLAC files with exactly the sound you heard.

- An existing file is never overwritten: the new one gets `-2` at the end.
- scarve reads each sample again after writing it, and only then gives it its
  name. If something goes wrong, it says why, and what you typed is still there.
- USB sticks formatted for Windows (FAT, exFAT) can't hold links. There, samples are
  only saved in `all`, and scarve says so.
- If you quit with `Ctrl`+`Q` while a sample is being saved, scarve finishes it
  first. `Ctrl`+`C` in the terminal, or closing the terminal, doesn't wait: that
  sample is lost.

## Run the tests

```sh
make check     # lint (ruff) + unit tests (pytest), no screen or sound card needed
```

The first run creates a `.venv` folder and installs scarve into it with its
dev tools (this needs `sudo apt install make python3-venv`); later runs reuse
it. `make clean` deletes it. GitHub Actions runs the same two checks on every
pull request (`.github/workflows/ci.yml`).
