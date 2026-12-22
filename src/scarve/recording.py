"""Reading a recording from disk. The file is only ever opened for reading.

A long recording is too big to keep in memory comfortably (an hour is about
1.3 GB once decoded), so only a summary stays there: the lowest and highest
value of every block of BLOCK frames. That is enough to draw the waveform
zoomed out. Zoomed in, the exact frames are read from the file as needed.

A "frame" is one instant of sound: one value for the left channel and one
for the right. There are 48000 frames per second in scatch's recordings.
"""

import os
from collections.abc import Callable
from pathlib import Path

import numpy as np
import soundfile as sf

BLOCK = 128           # frames summarised by one (lowest, highest) pair
READ_FRAMES = BLOCK * 2048  # frames decoded at a time while scanning: ~5 s
RETRY_FRAMES = BLOCK * 32    # same, once some damage was met: under 0.1 s
FORMATS = {"FLAC", "WAV", "WAVEX", "RF64"}  # the last two are WAV variants


class RecordingError(Exception):
    """The file can't be used. The text is meant for the user."""


class Recording:
    """Create it, call scan() once, then ask it for columns() and samples()."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._file = open_audio(path)
        self.rate: int = self._file.samplerate
        self.channels: int = self._file.channels
        self.expected = self._file.frames  # what the file says; may be wrong
        self.length = 0           # in frames; counted by scan()
        self.cut_short = False    # the file ended before it said it would
        self._low = self._high = np.zeros((0, self.channels), np.float32)
        self._cache_start = 0
        self._cache = np.zeros((0, self.channels), np.float32)

    def scan(self, progress: Callable[[float], None] = lambda done: None,
             cancelled: Callable[[], bool] = lambda: False) -> None:
        """Read the whole file once to build the summary. Runs in a thread."""
        lows, highs, length = [], [], 0
        step = READ_FRAMES
        file = open_audio(self.path)  # not self._file: samples() may be using it
        expected = file.frames
        try:
            while not cancelled():
                try:
                    data = file.read(step, dtype="float32", always_2d=True)
                except sf.LibsndfileError:  # damaged somewhere in this part
                    self.cut_short = True
                    if step == RETRY_FRAMES:
                        break
                    # Reading fails as a whole. Go through the same part again
                    # in small steps, to keep everything before the damage.
                    step = RETRY_FRAMES
                    file.close()
                    file = open_audio(self.path)
                    file.seek(length)
                    continue
                if len(data) == 0:
                    break
                data = np.nan_to_num(data)
                starts = np.arange(0, len(data), BLOCK)
                lows.append(np.minimum.reduceat(data, starts))
                highs.append(np.maximum.reduceat(data, starts))
                length += len(data)
                progress(min(1.0, length / max(1, expected)))
        finally:
            file.close()
        if cancelled():
            return
        if length == 0:
            raise RecordingError(f"There is no sound in this file: {self.path}")
        self._low, self._high = np.concatenate(lows), np.concatenate(highs)
        self.cut_short = self.cut_short or length < expected
        self.length = length

    def samples(self, start: int, stop: int) -> np.ndarray:
        """Exact frames start to stop (stop not included), one column per channel."""
        start, stop = max(0, start), min(self.length, stop)
        if stop <= start:
            return np.zeros((0, self.channels), np.float32)
        cache_stop = self._cache_start + len(self._cache)
        if not (self._cache_start <= start and stop <= cache_stop):
            # Read some more on each side, so that scrolling doesn't go back
            # to the disk for every picture.
            extra = max(4096, stop - start)
            first, last = max(0, start - extra), min(self.length, stop + extra)
            self._cache = self._read(first, last)
            self._cache_start = first
        return self._cache[start - self._cache_start:stop - self._cache_start]

    def _read(self, start: int, stop: int) -> np.ndarray:
        out = np.zeros((stop - start, self.channels), np.float32)
        try:
            self._file.seek(start)
            data = self._file.read(stop - start, dtype="float32", always_2d=True)
        except sf.LibsndfileError:  # deleted or damaged meanwhile: show silence
            return out
        out[:len(data)] = np.nan_to_num(data)
        return out

    def columns(self, start: float, span: float, count: int) -> tuple[np.ndarray, np.ndarray]:
        """Lowest and highest value in each of `count` equal slices of the view.

        Both arrays have one row per slice and one column per channel.
        """
        step = span / count  # frames per slice, so per pixel
        if step < 1:
            return self._columns_between_frames(start, span, count)
        # Always cut the sound at multiples of `step`, at most half a pixel away
        # from `start`. Cutting at `start` itself would put a loud frame now in
        # one slice, now in the next: the waveform would shimmer while scrolling.
        edges = (round(start / step) + np.arange(count + 1)) * step
        if step >= 2 * BLOCK:
            low, high, edges = self._low, self._high, edges / BLOCK
            offset = 0
        else:
            offset = int(edges[0])
            low = high = self.samples(offset, int(np.ceil(edges[-1])) + 1)
        index = np.clip(edges.astype(np.int64) - offset, 0, len(low) - 1)
        stop = max(index[-1], index[-2] + 1)
        # reduceat(data, [a, b, c]) gives the minimum of data[a:b], data[b:c], data[c:]
        return (np.minimum.reduceat(low[:stop], index[:-1]),
                np.maximum.reduceat(high[:stop], index[:-1]))

    def _columns_between_frames(self, start, span, count) -> tuple[np.ndarray, np.ndarray]:
        """Same, zoomed in so far that some slices hold no frame at all.

        The line joining the frames is measured at 4 points in each slice.
        """
        first = int(start)
        values = self.samples(first, int(start + span) + 2)
        where = start - first + np.arange(4 * count + 1) * (span / (4 * count))
        line = np.column_stack([np.interp(where, np.arange(len(values)), channel)
                                for channel in values.T])
        parts = line[:-1].reshape(count, 4, self.channels)
        return parts.min(axis=1), parts.max(axis=1)


def open_audio(path: Path) -> sf.SoundFile:
    """Open the file, or explain in plain words why it can't be used."""
    if not path.exists():
        raise RecordingError(f"This file doesn't exist: {path}")
    if not path.is_file():
        raise RecordingError(f"This isn't a file: {path}")
    try:
        with path.open("rb"):
            pass
    except OSError as exc:
        raise RecordingError(f"This file can't be read: {path}\n{exc.strerror}") from exc
    if path.stat().st_size == 0:
        raise RecordingError(f"This file is empty: {path}")
    try:
        # As bytes: some old file names can't be decoded, and soundfile would crash.
        file = sf.SoundFile(os.fsencode(path))
    except (sf.LibsndfileError, TypeError) as exc:  # TypeError: a ".raw" name
        raise RecordingError(
            f"This isn't a FLAC or WAV recording, or it is damaged: {path}") from exc
    if file.format not in FORMATS:
        file.close()
        raise RecordingError(f"Only FLAC and WAV files can be opened: {path}")
    if file.channels > 2:
        file.close()
        raise RecordingError(f"Only mono and stereo files can be opened: {path}")
    return file
