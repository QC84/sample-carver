"""Listening to the slice: prepare it completely first, then play it.

1. Prepared writes the slice to a temporary file, in a thread.
2. Player gives that file to `pacat`, a small program that plays raw sound
   (from the same package as scatch's `parec`). Nothing is computed while you
   listen, so moving windows or zooming can't make the sound stutter.

The threads only change a few plain attributes. The window looks at them for
every picture it draws, so they never touch Qt.
"""

import fcntl
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
from pathlib import Path

import numpy as np
import soundfile as sf

from .recording import READ_FRAMES, RETRY_FRAMES, Recording, RecordingError, open_audio
from .usage import human

SAMPLE_BYTES = 3            # 24 bits, like scatch's recordings
BUFFER_MS = 500             # sound kept ready, so that a busy computer causes no gap
CHUNK = 6 * 2048            # bytes given to pacat at a time: whole frames, mono or stereo
LATE_LOOP_SECONDS = 0.3     # see Player._feed. Must stay below BUFFER_MS
SPARE_DISK = 200 * 1024**2  # never fill the disk completely
CLOCK_GAIN = 0.05           # how strongly each report corrects the cursor
CLOCK_JUMP = 0.15           # further off than this (seconds), it jumps to the right place


def cache_dir() -> Path:
    """On disk. Not /tmp: Debian 13 keeps /tmp in RAM."""
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "scarve"


def to_24_bits(data: np.ndarray) -> bytes:
    """Sound values as pacat wants them: 3 bytes each, the lowest first."""
    if data.dtype != np.int32:  # decimal numbers from -1 to 1; louder is cut
        scaled = np.rint(np.nan_to_num(data).astype(np.float64) * 2**23)
        data = np.clip(scaled, -2**23, 2**23 - 1).astype(np.int32) << 8
    # A 32-bit number is 4 bytes. The lowest one is empty: leave it out.
    return data.astype("<i4").reshape(-1, 1).view(np.uint8)[:, 1:].tobytes()


class Prepared:
    """The sound from start to end, being written to a temporary file.

    `ready` becomes True when it can be played, or `error` says why it can't.
    The file has no name on disk, so the system deletes it as soon as scarve
    closes it, quits, crashes or is killed. There is never anything to clean up.
    """

    def __init__(self, recording: Recording, start: int, end: int) -> None:
        self.recording = recording
        self.start, self.end = start, end
        self.frame_bytes = recording.channels * SAMPLE_BYTES
        self.file = None
        self.progress = 0.0
        self.error: str | None = None
        self.ready = False
        self._cancelled = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def close(self) -> None:
        """Stop preparing if needed, and give the disk space back."""
        self._cancelled.set()
        self._thread.join()
        if self.file:
            self.file.close()

    def _run(self) -> None:
        folder = cache_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            needed = (self.end - self.start) * self.frame_bytes
            free = shutil.disk_usage(folder).free
            if free < needed + SPARE_DISK:
                self.error = (f"Not enough disk space to prepare this slice: "
                              f"it needs {human(needed + SPARE_DISK)}, {human(free)} is free")
                return
            self.file = tempfile.TemporaryFile(dir=folder)  # noqa: SIM115 - close() does it
            self._write()
            self.file.flush()
        except RecordingError as exc:
            self.error = str(exc).splitlines()[0]
        except sf.LibsndfileError:
            self.error = "This part of the recording can't be read"
        except OSError as exc:  # a full disk, a folder we may not write in...
            self.error = f"The slice can't be prepared in {folder}: {exc.strerror}"
        except Exception:  # noqa: BLE001 - or the window would wait forever
            traceback.print_exc()
            self.error = "This slice can't be prepared. The terminal says why"
        else:
            self.ready = not self._cancelled.is_set()

    def _write(self) -> None:
        position, step = self.start, READ_FRAMES
        source = open_audio(self.recording.path)  # its own: the window is using the other
        # Whole numbers are copied exactly. Decimal ones have to be converted.
        kind = "float32" if source.subtype in ("FLOAT", "DOUBLE") else "int32"
        try:
            source.seek(position)
            while position < self.end and not self._cancelled.is_set():
                try:
                    data = source.read(min(step, self.end - position), dtype=kind, always_2d=True)
                except sf.LibsndfileError:
                    # A damaged file: get as close to the damage as scan() did.
                    if step == RETRY_FRAMES:
                        raise
                    step = RETRY_FRAMES
                    source.close()
                    source = open_audio(self.recording.path)
                    source.seek(position)
                    continue
                if len(data) == 0:
                    raise RecordingError("The recording changed on disk: open it again")
                self.file.write(to_24_bits(data))
                position += len(data)
                self.progress = (position - self.start) / (self.end - self.start)
        finally:
            source.close()


class Player:
    """Plays a Prepared slice, from `origin` to its end, then again if looping.

    `finished` becomes True when the sound is over. If it broke, `error` says so
    in plain words, and `detail` holds what pacat said.
    """

    def __init__(self, sound: Prepared, origin: int, loop: bool,
                 can_loop: bool = True) -> None:
        self.sound = sound
        self.origin = origin
        self.can_loop = can_loop
        self.loop = loop and can_loop  # can be changed while playing
        self.finished = False
        self.error: str | None = None
        self.detail = ""
        self._stopping = threading.Event()
        self._given = 0  # frames given to pacat so far
        # (seconds played, what our clock said when the sound began)
        self._heard: tuple[float, float] | None = None
        self._reports = 0
        self._furthest = 0  # frame
        rate, channels = sound.recording.rate, sound.recording.channels
        command = ["pacat", "--playback", "--raw", "--format=s24le", f"--rate={rate}",
                   f"--channels={channels}", f"--latency-msec={BUFFER_MS}",
                   "--client-name=scarve", "--stream-name=slice",
                   "--verbose"]  # makes it say how much was played, for the cursor
        self._threads: list[threading.Thread] = []
        try:
            self._pacat = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, bufsize=0, env={**os.environ, "LC_ALL": "C"})
        except OSError as exc:
            self._pacat = None
            self.finished = True
            self.error = ("To play sound, scarve needs: sudo apt install pulseaudio-utils"
                          if isinstance(exc, FileNotFoundError) else "The sound can't be played")
            self.detail = str(exc)
            return
        # The pipe to pacat holds 64 kB by default, up to several seconds of
        # sound. Make it about 0.1 s, so that turning the loop off acts soon.
        fcntl.fcntl(self._pacat.stdin, fcntl.F_SETPIPE_SZ,
                    max(4096, rate * sound.frame_bytes // 10))
        self._threads = [threading.Thread(target=self._feed, daemon=True),
                         threading.Thread(target=self._listen, daemon=True)]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        """Cut the sound at once."""
        self._stopping.set()
        if self._pacat:
            self._pacat.kill()  # asked politely, it could play what it still holds
        for thread in self._threads:
            thread.join()

    @property
    def position(self) -> int:
        """The frame being heard now."""
        if self._heard is None:
            return self.origin
        told, began = self._heard
        # Go on by our own clock, but not far from the last report: if the sound
        # is stuck, the cursor must be too. Small corrections never move it back.
        seconds = min(told + 0.25, time.monotonic() - began)
        frame = max(0, min(self._given - 1, int(seconds * self.sound.recording.rate)))
        if self._furthest - frame < CLOCK_JUMP * self.sound.recording.rate:
            frame = max(frame, self._furthest)
        self._furthest = frame
        first_round = self.sound.end - self.origin
        if frame < first_round:
            return self.origin + frame
        return self.sound.start + (frame - first_round) % (self.sound.end - self.sound.start)

    def _report(self, told: float, now: float) -> None:
        """pacat says how much was played, about 20 times a second.

        It is right on average, but up to 20 ms early or late, which looks like
        shaking when zoomed in. So don't believe each report: our own clock runs
        steadily, and they only correct it little by little.
        """
        if told <= 0:  # not started yet
            return
        began = now - told
        if self._heard and abs(began - self._heard[1]) < CLOCK_JUMP:
            self._reports += 1
            gain = max(CLOCK_GAIN, 1 / self._reports)  # the first ones: a plain average
            began = self._heard[1] + gain * (began - self._heard[1])
        else:
            self._reports = 1
        self._heard = told, began

    def _feed(self) -> None:
        """Thread: give the sound to pacat, which takes it as fast as it plays."""
        sound, pipe = self.sound, self._pacat.stdin
        size = (sound.end - sound.start) * sound.frame_bytes
        at = (self.origin - sound.start) * sound.frame_bytes
        try:
            while not self._stopping.is_set():
                if at == size:
                    if not self._loop_again():
                        break
                    at = 0
                data = os.pread(sound.file.fileno(), CHUNK, at)
                if not data:
                    break
                at += len(data)
                if self.loop and len(data) == size:  # a tiny slice: repeat it in one go
                    data *= CHUNK // size
                self._write(pipe, data)
        except OSError:  # pacat is gone. _listen finds out why.
            pass
        finally:
            pipe.close()  # tells pacat to play what it has, then to quit

    def _loop_again(self) -> bool:
        """The whole slice was given to pacat: start over?

        It is still playing the last half second, during which L may be pressed.
        """
        if self._given < self.sound.recording.rate:
            # Under a second: pacat may be waiting for more before it starts.
            return self.loop
        deadline = time.monotonic() + LATE_LOOP_SECONDS
        while not self.loop and time.monotonic() < deadline:
            if self._stopping.wait(0.02):
                return False
        return self.loop

    def _write(self, pipe, data: bytes) -> None:
        # Counted before writing: pacat can't have played it yet, but it may
        # play part of it before write() returns.
        self._given += len(data) // self.sound.frame_bytes
        left = memoryview(data)
        while left:
            left = left[pipe.write(left):]

    def _listen(self) -> None:
        """Thread: read what pacat says until it quits."""
        said = b""
        while text := self._pacat.stderr.read(4096):
            said = (said + text)[-4096:]
            if times := re.findall(rb"Time: ([\d.]+) sec", said):
                self._report(float(times[-1]), time.monotonic())
                said = said[said.rfind(b"Time: ") + 5:]  # don't read it twice
        self._pacat.stderr.close()
        if self._pacat.wait() != 0 and not self._stopping.is_set():
            lines = re.split(r"[\r\n]+", said.decode(errors="replace"))
            self.detail = "\n".join(line.strip() for line in lines if line.strip())
            self.error = "The computer's sound system stopped. Press Space to try again"
        self.finished = True
