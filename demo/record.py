"""Makes the README's GIFs. Run it with `make demo`. Needs ffmpeg.

scarve's real window is drawn in memory: nothing opens on your screen, no sound is
played, and your own samples aren't touched. The music is made up below, and the
library is in a temporary folder.

Time is simulated: each picture is 1/FPS second after the one before, however long
it takes to draw. So the GIFs are the same on a slow computer. The bar with the
keys, under the window, is added here: it isn't part of scarve.
"""

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # draw in memory. Before Qt starts

import numpy as np
import soundfile as sf
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from scarve import window as window_module
from scarve.library import SOFTWARE
from scarve.recording import Recording
from scarve.window import Window

HERE = Path(__file__).parent
FPS = 20  # a GIF counts in hundredths of a second, so 1/FPS must be a whole number of them
WIDTH, HEIGHT, KEYS_HEIGHT = 800, 420, 46
RATE = 48000
BEAT = 0.5  # seconds, so 120 beats per minute
BREAK = 8.0, 12.0  # the drums that the demo cuts out, in seconds
Key = Qt.Key


def music() -> np.ndarray:
    """20 seconds: soft chords, with drums alone in the middle."""
    rng = np.random.default_rng(1)  # always the same "random" noise
    t = np.arange(20 * RATE) / RATE
    outside = (t < BREAK[0]) | (t >= BREAK[1])
    left, right = np.zeros_like(t), np.zeros_like(t)
    for note, tune in ((110, 1.0), (164.8, 1.003), (220, 0.998), (277.2, 1.001)):
        swell = 0.6 + 0.4 * np.sin(2 * np.pi * t / 4 + note)
        left += 0.09 * swell * np.sin(2 * np.pi * note * t) * outside
        right += 0.09 * swell * np.sin(2 * np.pi * note * tune * t) * outside

    def hit(at: float, sound: np.ndarray, pan: float = 0.5) -> None:
        first = round(at * RATE)
        left[first:first + len(sound)] += sound * (1.5 - pan)
        right[first:first + len(sound)] += sound * (0.5 + pan)

    s = np.arange(round(0.3 * RATE)) / RATE
    kick = 0.75 * np.sin(2 * np.pi * (45 * s + 6 * (1 - np.exp(-s * 25)))) * np.exp(-s * 13)
    snare = (0.4 * rng.uniform(-1, 1, len(s)) + 0.2 * np.sin(2 * np.pi * 190 * s)) * np.exp(-s * 20)
    hat = 0.13 * rng.uniform(-1, 1, len(s)) * np.exp(-s * 60)
    for bar in np.arange(*BREAK, 4 * BEAT):
        for beat, sound, pan in ((0, kick, .5), (1, snare, .5), (1.75, kick, .5), (2.5, kick, .5),
                                 (3, snare, .5), *((n / 2, hat, .3 + .4 * (n % 2)) for n in range(8))):
            hit(bar + beat * BEAT, sound, pan)
    return np.clip(np.column_stack([left, right]), -1, 1)


class Clock:
    now = 0.0  # simulated seconds


class SilentPlayer:
    """Stands in for Player: the cursor moves, but nothing is played."""

    def __init__(self, sound, origin: int, loop: bool, can_loop: bool = True) -> None:
        self.sound, self.origin, self.loop, self.can_loop = sound, origin, loop, can_loop
        self.error, self.detail, self._since = None, "", Clock.now

    @property
    def _played(self) -> int:
        return self.origin - self.sound.start + round((Clock.now - self._since) * RATE)

    @property
    def position(self) -> int:
        return self.sound.start + self._played % (self.sound.end - self.sound.start)

    @property
    def finished(self) -> bool:
        return not self.loop and self._played >= self.sound.end - self.sound.start

    def stop(self) -> None:
        pass


class Film:
    """Presses keys on a window, and films it."""

    def __init__(self, window: Window, path: Path) -> None:
        self.window, self.path = window, path
        self.caps: list[str] = []  # the keys shown under the window
        self.caption = ""
        # One palette for the whole film, and no dithering: sharp, and a small file.
        self._ffmpeg = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
             "-s", f"{WIDTH}x{HEIGHT + KEYS_HEIGHT}", "-r", str(FPS), "-i", "-", "-vf",
             ("split[a][b];[a]palettegen=max_colors=64:stats_mode=full[p];"
              "[b][p]paletteuse=dither=none:diff_mode=rectangle"), str(path)],
            stdin=subprocess.PIPE)

    def close(self) -> None:
        self._ffmpeg.stdin.close()
        if self._ffmpeg.wait():
            raise SystemExit("ffmpeg failed: see above")
        print(f"{self.path}: {self.path.stat().st_size / 1e6:.1f} MB")

    def say(self, caption: str, *caps: str) -> None:
        self.caption, self.caps = caption, list(caps)

    def picture(self) -> None:
        """Let 1/FPS second go by, then film."""
        Clock.now += 1 / FPS
        for _ in range(3):  # like the real window, about 60 small steps per second
            self.window.tick(1 / FPS / 3)
        if self.window.playing:
            self.window._follow_playback()
        QApplication.processEvents()
        image = QImage(WIDTH, HEIGHT + KEYS_HEIGHT, QImage.Format.Format_RGB888)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPixmap(0, 0, self.window.grab())
        self._draw_keys(painter)
        painter.end()
        rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1)
        self._ffmpeg.stdin.write(rows[:, :WIDTH * 3].tobytes())

    def wait(self, seconds: float) -> None:
        for _ in range(round(seconds * FPS)):
            self.picture()

    def _draw_keys(self, painter: QPainter) -> None:
        painter.fillRect(QRectF(0, HEIGHT, WIDTH, KEYS_HEIGHT), QColor("#e9edf1"))
        x, middle = 16.0, HEIGHT + KEYS_HEIGHT / 2
        font = QFont(self.window.font())
        font.setPixelSize(15)
        for cap in self.caps:
            font.setBold(True)
            painter.setFont(font)
            wide = QFontMetricsF(font).horizontalAdvance(cap) + 20
            box = QRectF(x, middle - 14, max(28.0, wide), 28)
            painter.setPen(QPen(QColor("#8a949e"), 1.5))
            painter.setBrush(QColor("#ffffff"))
            painter.drawRoundedRect(box, 5, 5)
            painter.setPen(QColor("#14171b"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, cap)
            x = box.right() + 8
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor("#14171b"))
        painter.drawText(QRectF(x + 4, HEIGHT, WIDTH, KEYS_HEIGHT),
                         Qt.AlignmentFlag.AlignVCenter, self.caption)

    # ---- keys ----------------------------------------------------------

    def _target(self):
        """The panel's field when it is open, or else the window."""
        panel = self.window.panel
        if not panel.isVisible():
            return self.window
        return panel.tags if self._in_tags else panel.name

    _in_tags = False

    def tap(self, key: Key, cap: str, caption: str, then: float = 1.0) -> None:
        self.say(caption, cap)
        QTest.keyClick(self._target(), key)
        self.wait(then)

    def hold(self, keys: dict, caption: str, until, then: float = 0.5) -> None:
        """Hold `keys` ({key: its name}) until `until()` is true."""
        self.say(caption, *keys.values())
        for key in keys:
            QTest.keyPress(self.window, key)
        while not until():
            self.picture()
        for key in reversed(keys):
            QTest.keyRelease(self.window, key)
        self.wait(then)

    def type(self, text: str) -> None:
        for letter in text:
            QTest.keyClicks(self._target(), letter)
            self.wait(0.1)


def open_window(recording: Path, library: Path) -> Window:
    window = Window(Recording(recording), library)
    window.resize(WIDTH, HEIGHT)
    window.show()
    wait_for(lambda: window.selection)
    # Film.picture() makes time go by instead. The CPU figure would be the one of
    # filming, not of scarve, so it isn't shown.
    window._timer.timeout.disconnect()
    window._play_timer.timeout.disconnect()
    window._usage_timer.stop()
    window._usage = ""
    return window


def wait_for(done) -> None:
    """For what scarve does in its threads, in real time: reading, saving."""
    deadline = time.monotonic() + 30
    while not done():
        if time.monotonic() > deadline:
            raise SystemExit("scarve took too long")
        QTest.qWait(5)


def mark_and_listen(film: Film) -> None:
    window = film.window
    chosen = window.selection
    first, last = (round(second * RATE) for second in BREAK)
    film.say("A recording, with drums in the middle")
    film.wait(1.5)
    film.hold({Key.Key_D: "D"}, "Move Start", lambda: chosen.start > first - 0.5 * RATE)
    film.tap(Key.Key_Tab, "Tab", "Go to End")
    film.hold({Key.Key_A: "A"}, "Move End", lambda: chosen.end < last + 0.5 * RATE)
    # Not closer: both markers stay visible, and scrolling makes a GIF much bigger.
    film.hold({Key.Key_W: "W"}, "Zoom in", lambda: window.view.span < 6.6 * RATE)
    film.hold({Key.Key_K: "K", Key.Key_A: "A"}, "Move slowly, to be precise",
              lambda: chosen.end <= last)
    film.tap(Key.Key_Tab, "Tab", "Go to Start")
    film.hold({Key.Key_K: "K", Key.Key_D: "D"}, "Move slowly, to be precise",
              lambda: chosen.start >= first - 0.01 * RATE)
    film.tap(Key.Key_L, "L", "Turn the loop on", then=0.8)
    film.say("Listen", "Space")
    QTest.keyClick(window, Key.Key_Space)
    wait_for(lambda: window._prepared.ready)
    film.wait(5.5)
    film.tap(Key.Key_Escape, "Esc", "Stop", then=1.5)


def save_and_tag(film: Film) -> None:
    window = film.window
    first, last = (round(second * RATE) for second in BREAK)
    window.selection.start, window.selection.end = first, last
    window.view.zoom(3, first)
    window.view.follow(first, "start")
    film.say("The slice is ready")
    film.wait(1.2)
    film.tap(Key.Key_Return, "Enter", "Save it", then=1.0)
    film.say("Give it a name")
    film.type("dusty break")
    film.wait(0.6)
    film._in_tags = True
    QTest.keyClick(window.panel.name, Key.Key_Down)
    film.say("Go to the tags. Those used before are suggested", "↓")
    film.wait(1.6)
    film.say("Start typing a tag")
    film.type("dr")
    film.wait(0.8)
    film.tap(Key.Key_Tab, "Tab", "Complete it", then=1.2)
    film.say("Type a new one")
    film.type("dusty")
    film.wait(0.4)
    film.tap(Key.Key_Space, "Space", "Finish it", then=1.0)
    film.say("Save", "Enter")
    QTest.keyClick(window.panel.tags, Key.Key_Return)
    wait_for(lambda: not window.panel.isVisible())
    film.wait(3.5)


def main() -> None:
    if not shutil.which("ffmpeg"):
        raise SystemExit("This needs ffmpeg: sudo apt install ffmpeg")
    app = QApplication([])
    app.setCursorFlashTime(0)  # it blinks in real time, not in ours
    window_module.Player = SilentPlayer
    with tempfile.TemporaryDirectory(prefix="scarve-demo-") as home:
        os.environ["HOME"] = home  # shown as "~", and scarve's cache goes there too
        os.environ.pop("XDG_CACHE_HOME", None)
        recording = Path(home, "scatch-20261222-000330.flac")
        sf.write(recording, music(), RATE, subtype="PCM_24")
        library = Path(home, "Samples", "library")
        (library / "all").mkdir(parents=True)
        for name, tags in (("kick", "drums"), ("night-rain", "ambient"), ("snare", "drums")):
            with sf.SoundFile(library / "all" / f"{name}.flac", "w", RATE, 1, "PCM_24") as file:
                file.software, file.genre = SOFTWARE, tags
                file.write(np.zeros(100))
        for name, scene in (("mark-and-listen", mark_and_listen), ("save-and-tag", save_and_tag)):
            window = open_window(recording, library)
            film = Film(window, HERE / f"{name}.gif")
            try:
                scene(film)
            finally:
                film.close()
                window.close()


if __name__ == "__main__":
    main()
