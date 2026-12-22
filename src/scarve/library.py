"""The library of finished samples: naming, tagging and saving them. No Qt here.

    library/all/dusty-break.flac       the samples themselves, all of them
    library/drums/dusty-break.flac     a link to ../all/dusty-break.flac
    library/lofi/dusty-break.flac      another one

A link takes no space: opening it opens the sample. The tags are also written
inside each sample, and that is what counts: when scarve starts, missing links
are made again from them, and links that don't match them are removed. TITLE is
the name, GENRE the tags ("drums; lofi"), COMMENT where the sample comes from.
"""

import os
import re
import shutil
import sys
import threading
import traceback
from collections import Counter
from pathlib import Path

import numpy as np
import soundfile as sf

from .playback import SAMPLE_BYTES, Prepared
from .recording import READ_FRAMES

SOFTWARE = "scarve"   # written in each sample, to tell ours from other files
MAX_NAME_BYTES = 200  # Linux allows 255; this leaves room for "-2.flac"
ALL = "all"           # the folder of the samples themselves
HIDDEN = ".scarve-{pid}.flac"  # the name of a sample while it is being written


def clock(seconds: float) -> str:
    """72.5 -> "1:12.500"."""
    ms = round(seconds * 1000)
    return f"{ms // 60000}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def default_name(recording: Path, seconds: float) -> str:
    """The recording and the position, e.g. "scatch-20261222-000330-1m13s"."""
    return f"{readable(recording.stem)}-{int(seconds) // 60}m{int(seconds) % 60:02}s"


def readable(file_name: str) -> str:
    """Some old file names hold letters that can't be decoded, nor written in a
    sample. They become "?"."""
    return file_name.encode(errors="replace").decode()


def clean_tag(text: str) -> str:
    """" Lo   Fi" -> "lo fi"."""
    return " ".join(text.lower().split())


def typed_tags(text: str) -> list[str]:
    """What was typed, where only a space ends a tag: "Lo-fi drums" -> 2 tags."""
    return split_tags(",".join(without_separators(text).split()))


def without_separators(text: str) -> str:
    """Commas and semicolons separate the tags in a sample: never inside one."""
    return re.sub("[,;]", "", text)


def split_tags(text: str) -> list[str]:
    """The tags written in a sample: "Drums; lo  fi;drums" -> ["drums", "lo fi"]."""
    tags = (clean_tag(tag) for tag in re.split("[,;]", text))
    return list(dict.fromkeys(tag for tag in tags if tag))  # each one once, in order


def safe_name(text: str) -> str:
    """For a file or a folder: "dusty break" -> "dusty-break". May be empty."""
    # Not allowed in a file name, on Linux or on a USB stick made for Windows.
    name = re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|\s]+', "-", text).strip("-. ")
    # Too long: cut it, but never in the middle of a character like "é".
    return name.encode()[:MAX_NAME_BYTES].decode(errors="ignore")


def link(library: Path, sample: str, tags: list[str]) -> list[str]:
    """Have a link to all/`sample` in the folder of each tag, and in no other.

    A link may be left from a deleted sample that had the same name. Real files
    are never removed. Safe to do again. OSError if it isn't possible: a USB
    stick formatted for Windows has no links.
    Returns the tags that can't have a folder, because a file has their name.
    """
    blocked = []
    # A tag called "all" needs no link: they are all there already.
    wanted = list(dict.fromkeys(name for tag in tags if (name := safe_name(tag)) not in ("", ALL)))
    target = Path("..", ALL, sample)  # relative, so that the library can be moved
    for folder in library.iterdir():
        old = folder / sample
        if (folder.name not in wanted and not folder.is_symlink()
                and old.is_symlink() and old.readlink() == target):
            remove_link(old)
    for name in wanted:
        folder = library / name
        try:
            folder.mkdir(exist_ok=True)
        except FileExistsError:
            blocked.append(name)
            continue
        try:
            (folder / sample).symlink_to(target)
        except FileExistsError:  # already linked, or a file of theirs: leave it
            pass
        except OSError:
            remove_if_empty(folder)
            raise
    return blocked


def remove_link(path: Path) -> None:
    """And its folder, if nothing else is in it."""
    path.unlink(missing_ok=True)
    remove_if_empty(path.parent)


def remove_if_empty(folder: Path) -> None:
    try:
        folder.rmdir()  # only works if nothing is in it
    except OSError:
        pass


def remove_dead_links(library: Path) -> None:
    """Forget samples that were deleted from "all", or renamed there.

    Only links to "all" that lead nowhere are removed, never a real file.
    """
    for path in library.glob("*/*.flac"):
        if (path.is_symlink() and not path.exists()
                and path.readlink().parent == Path("..", ALL)):
            remove_link(path)


class KnownTags:
    """The tags already used. When scarve starts, a thread reads them from the
    samples, and repairs the links in passing."""

    def __init__(self, library: Path) -> None:
        self._library = library
        self._count: Counter[str] = Counter()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def add(self, tags: list[str]) -> None:
        with self._lock:
            self._count.update(tags)

    def has(self, tag: str) -> bool:
        with self._lock:
            return clean_tag(tag) in self._count

    def suggest(self, typed: str, chosen: list[str]) -> list[str]:
        """Tags that start with what is being typed, most used first."""
        typed = clean_tag(typed)
        used = {*chosen, typed}
        with self._lock:
            ranked = sorted(self._count.items(), key=lambda item: (-item[1], item[0]))
        return [tag for tag, _ in ranked if tag.startswith(typed) and tag not in used]

    def _read(self) -> None:
        try:
            remove_dead_links(self._library)
        except OSError as exc:
            print(f"Some links couldn't be checked: {exc}", file=sys.stderr)
        for path in (self._library / ALL).glob("*.flac"):
            if path.name.startswith("."):  # being written
                continue
            try:
                with sf.SoundFile(os.fsencode(path)) as file:  # see open_audio()
                    ours, tags = file.software.startswith(SOFTWARE), split_tags(file.genre)
                if ours:
                    self.add(tags)
                    link(self._library, path.name, tags)
            except (sf.SoundFileError, OSError):  # not a sample of ours: never mind
                continue


def remove_leftovers(library: Path) -> None:
    """Delete the unfinished files of a scarve that was killed while saving."""
    for path in (library / ALL).glob(HIDDEN.format(pid="*")):
        pid = path.stem.rpartition("-")[2]
        if pid.isdigit() and not Path("/proc", pid).exists():
            path.unlink(missing_ok=True)


class Saver:
    """Writes one sample, in a thread. Ends with `path`, or `error` in plain words.

    The sound is what Prepared holds, so exactly what was heard. It goes to a
    hidden file, is read again to be sure, and only then gets its real name:
    a file you can see is always complete. The links come last. If they can't be
    made, the sample is still saved, and `linked` is False. `blocked` holds the
    tags that have no folder because a file has their name.
    """

    def __init__(self, sound: Prepared, library: Path, name: str, tags: list[str]) -> None:
        self.tags = tags
        self.progress = 0.0
        self.path: Path | None = None
        self.error: str | None = None
        self.detail = ""  # the technical side of `error`
        self.finished = False
        self.linked = True
        self.blocked: list[str] = []
        self._sound, self._library = sound, library
        # "kick.flac" was typed: the name is "kick", or the file would be kick.flac.flac.
        self._name = re.sub(r"(?<=.)\.(flac|wav)$", "", name, flags=re.IGNORECASE)
        self._folder = library / ALL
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
                path = self._give_name(hidden)
                try:
                    self.blocked = link(self._library, path.name, self.tags)
                except Exception as exc:  # noqa: BLE001 - the sample itself is saved
                    self.linked, self.detail = False, repr(exc)
                self.path = path
        except FileNotFoundError:
            self.error = f"This folder doesn't exist any more: {self._folder}"
        except (OSError, sf.SoundFileError, AssertionError, EOFError) as exc:
            # soundfile only says "assertion failed" when the disk is full.
            self.error, self.detail = self._explain(exc), repr(exc)
        except Exception as exc:  # noqa: BLE001 - never lose a sample without a word
            self.error, self.detail = self._explain(exc), traceback.format_exc()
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
            file.comment = (f"From {readable(recording.path.name)}, "
                            f"{clock(sound.start / recording.rate)}"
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
        stem, number = safe_name(self._name) or "sample", 1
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
