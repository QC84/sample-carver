# sample-carver (`scarve`)

Turns recordings into a clean library of tagged samples, without touching the
mouse: mark the start and end, listen to the loop, save with a name and tags.

It is the companion of [scatch](https://github.com/QC84/sample-catcher), which
records what your computer is playing.

**Early days:** only `scarve --version` and `scarve --help` work so far.
Marking and listening come next, then saving and tagging.

## Install (Debian 13)

```sh
sudo apt install pipx
git clone https://github.com/QC84/sample-carver.git
cd sample-carver
pipx install .
pipx ensurepath   # makes sure ~/.local/bin is on your PATH (reopen your terminal)
```

## Run the tests

```sh
make check     # lint (ruff) + unit tests (pytest), no sound card needed
```

The first run creates a `.venv` folder and installs scarve into it with its
dev tools (this needs `sudo apt install make python3-venv`); later runs reuse
it. `make clean` deletes it. GitHub Actions runs the same two checks on every
pull request (`.github/workflows/ci.yml`).
