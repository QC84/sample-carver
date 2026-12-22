"""The folder of finished samples: naming, tagging and saving them. No Qt here.

A sample is a 24-bit FLAC. Its tags are in the file name, so that any file
manager finds them, and inside the file, so that they survive a renaming:
TITLE is the name, GENRE the tags ("drums; lofi"), COMMENT where it comes from.
"""

import os
import re
import shutil
import threading
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf

from .playback import SAMPLE_BYTES, Prepared
from .recording import READ_FRAMES

SOFTWARE = "scarve"   # written in each sample, to tell ours from other files
MAX_NAME_BYTES = 200  # Linux allows 255; this leaves room for "-2.flac"
HIDDEN = ".scarve-{pid}.flac"  # the name of a sample while it is being written


def clock(seconds: float) -> str:
    """72.5 -> "1:12.500"."""
    ms = round(seconds * 1000)
    return f"{ms // 60000}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def default_name(recording: Path, seconds: float) -> str:
    """The recording and the position, e.g. "scatch-20261222-000330-1m13s"."""
    return f"{recording.stem}-{int(seconds) // 60}m{int(seconds) % 60:02}s"


def split_tags(text: str) -> list[str]:
    """"Drums, lo  fi,drums," -> ["drums", "lo fi"]."""
    tags = (" ".join(tag.lower().split()) for tag in re.split("[,;]", text))
    return list(dict.fromkeys(tag for tag in tags if tag))  # each one once, in order


def file_stem(name: str, tags: list[str]) -> str:
    """The file name, without ".flac": "dusty-break_drums_lofi"."""
    # Not allowed in a file name, on Linux or on a USB stick made for Windows.
    parts = [re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|\s]+', "-", part).strip("-. ")
             for part in (name, *tags)]
    stem = "_".join(part for part in parts if part) or "sample"
    # Too long: cut it, but never in the middle of a character like "é".
    return stem.encode()[:MAX_NAME_BYTES].decode(errors="ignore")


class KnownTags:
    """The tags already used in the folder, read by a thread when scarve starts."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._count: Counter[str] = Counter()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def add(self, tags: list[str]) -> None:
        with self._lock:
            self._count.update(tags)

    def suggest(self, text: str) -> list[str]:
        """Tags for what is being typed after the last comma, most used first."""
        *before, typed = re.split("[,;]", text)
        typed = " ".join(typed.lower().split())
        used = {*split_tags(",".join(before)), typed}
        with self._lock:
            ranked = sorted(self._count.items(), key=lambda item: (-item[1], item[0]))
        return [tag for tag, _ in ranked if tag.startswith(typed) and tag not in used]

    def _read(self) -> None:
        for path in self._folder.rglob("*.flac"):
            if path.name.startswith("."):  # being written
                continue
            try:
                with sf.SoundFile(path) as file:
                    if file.software.startswith(SOFTWARE):
                        self.add(split_tags(file.genre))
            except (sf.SoundFileError, OSError):  # not a sample of ours: never mind
                continue


def remove_leftovers(folder: Path) -> None:
    """Delete the unfinished files of a scarve that was killed while saving."""
    for path in folder.glob(HIDDEN.format(pid="*")):
        pid = path.stem.rpartition("-")[2]
        if pid.isdigit() and not Path("/proc", pid).exists():
            path.unlink(missing_ok=True)


class Saver:
    """Writes one sample, in a thread. Ends with `path`, or `error` in plain words.

    The sound is what Prepared holds, so exactly what was heard. It goes to a
    hidden file, is read again to be sure, and only then gets its real name:
    a file you can see is always complete.
    """

    def __init__(self, sound: Prepared, folder: Path, name: str, tags: list[str]) -> None:
        self.tags = tags
        self.progress = 0.0
        self.path: Path | None = None
        self.error: str | None = None
        self.detail = ""  # the technical side of `error`
        self.finished = False
        self._sound, self._folder, self._name = sound, folder, name
        self._cancelled = threading.Event()
        self._thread = threading.Thread(target=self._run)  # not a daemon: see wait()
        self._thread.start()

    def cancel(self) -> None:
        self._cancelled.set()
        self._thread.join()

    def wait(self) -> None:
        """Let it finish, even when scarve is quitting."""
        self._thread.join()

    def _run(self) -> None:
        hidden = self._folder / HIDDEN.format(pid=os.getpid())
        try:
            while not self._sound.ready and not self._cancelled.is_set():
                if self._sound.error:
                    self.error = self._sound.error
                    return
                self.progress = self._sound.progress / 3
                self._cancelled.wait(0.02)
            if not self._cancelled.is_set():
                hidden.open("wb").close()  # fails with a clear reason, unlike soundfile
                self._write(hidden)
                self._check(hidden)
            if not self._cancelled.is_set():
                self.path = self._give_name(hidden)
        except FileNotFoundError:
            self.error = f"This folder doesn't exist any more: {self._folder}"
        except (OSError, sf.SoundFileError, AssertionError, EOFError) as exc:
            # soundfile only says "assertion failed" when the disk is full.
            self.error, self.detail = self._explain(exc), repr(exc)
        finally:
            try:
                hidden.unlink(missing_ok=True)
            except OSError:  # the disk went away: nothing left to clean
                pass
            self.finished = True

    def _explain(self, exc: Exception) -> str:
        if isinstance(exc, PermissionError) or getattr(exc, "errno", None) == 30:  # read-only
            return f"scarve isn't allowed to write in {self._folder}"
        try:
            free = shutil.disk_usage(self._folder).free
        except OSError:
            return f"This folder can't be reached any more: {self._folder}"
        if free < (self._sound.end - self._sound.start) * self._sound.frame_bytes:
            return f"There isn't enough free space in {self._folder}"
        return f"The sample couldn't be written in {self._folder}"

    def _blocks(self):
        """The prepared sound, as whole numbers, a few seconds at a time."""
        sound, at = self._sound, 0
        while not self._cancelled.is_set():
            data = os.pread(sound.file.fileno(), READ_FRAMES * sound.frame_bytes, at)
            if not data:
                return
            at += len(data)
            # 3 bytes each -> 4 bytes, the lowest one empty: undoes to_24_bits().
            wide = np.zeros((len(data) // SAMPLE_BYTES, 4), np.uint8)
            wide[:, 1:] = np.frombuffer(data, np.uint8).reshape(-1, SAMPLE_BYTES)
            yield wide.view("<i4").reshape(-1, sound.recording.channels)

    def _advance(self, frames: int) -> None:
        self.progress += frames / (self._sound.end - self._sound.start) / 3

    def _write(self, path: Path) -> None:
        sound, recording = self._sound, self._sound.recording
        with sf.SoundFile(path, "w", recording.rate, recording.channels,
                          "PCM_24", format="FLAC") as file:
            file.software = SOFTWARE
            file.title = self._name
            if self.tags:  # soundfile refuses an empty text
                file.genre = "; ".join(self.tags)
            file.comment = (f"From {recording.path.name}, {clock(sound.start / recording.rate)}"
                            f" to {clock(sound.end / recording.rate)}")
            for block in self._blocks():
                file.write(block)
                self._advance(len(block))
        with path.open("rb") as file:
            os.fsync(file.fileno())  # really on the disk, not just on its way

    def _check(self, path: Path) -> None:
        """Compare the file with the sound. A full disk may give no other sign."""
        with sf.SoundFile(path) as file:
            for block in self._blocks():
                if not np.array_equal(file.read(len(block), dtype="int32", always_2d=True), block):
                    raise EOFError
                self._advance(len(block))

    def _give_name(self, hidden: Path) -> Path:
        stem, number = file_stem(self._name, self.tags), 1
        while True:
            path = self._folder / (f"{stem}.flac" if number == 1 else f"{stem}-{number}.flac")
            try:
                # "x" creates the file, or fails if there is one: this way the
                # name is ours, and nothing is ever overwritten.
                path.open("x").close()
            except FileExistsError:
                number += 1
                continue
            try:
                return hidden.replace(path)
            except OSError:
                path.unlink(missing_ok=True)
                raise
