"""The scarve window: draws the waveform and reacts to the keyboard.

Qt calls keyPressEvent and keyReleaseEvent when keys go down and up. While a
move or zoom key is down, a timer calls tick() as often as the screen can show a
new picture, and each call moves or zooms a little: that is what makes it smooth.
"""

import sys
import time
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .library import KnownTags, Saver, clock, default_name
from .panel import SavePanel
from .playback import Player, Prepared
from .recording import Recording, RecordingError
from .selection import Selection, View
from .usage import CpuMeter, human, used_ram

# Feel of the keys. First guesses, meant to be tuned by trying them.
CROSSING_SECONDS = 4.0   # holding a move key crosses the window in this time
SLOW, FAST = 0.1, 4.0    # what holding K or I multiplies the speed by
RAMP_SECONDS = 0.3       # time to reach full speed, so that a tap is precise
ZOOM, ZOOM_SLOW, ZOOM_FAST = 2.0, 1.25, 8.0  # what one tap of W or S does
ZOOM_PAUSE_SECONDS = 0.3  # keep it down this long and it zooms smoothly...
# ...at this speed: 3 means that in one second it doubles 3 times (8 times closer)
ZOOM_RATE, ZOOM_RATE_SLOW, ZOOM_RATE_FAST = 3.0, 0.75, 8.0
SLIDE_SECONDS = 0.7  # how long the view takes to slide to the marker's zone
MAX_PICTURES = 60    # per second, even if the screen can show more: each one costs CPU
SLOW_PICTURES = 30   # per second, while a marker moves with K: it goes less than 2
                     # pixels further each time, so more pictures would hardly show
USAGE_MS = 1000  # how often the CPU and RAM figures change
LAST_SECONDS = 2.0  # what Ctrl+Space plays
NOTICE_MS, ERROR_MS = 2500, 8000  # how long a message stays
SAVE_MS = 50     # how often the progress of a save is shown

KEYS = {
    Qt.Key.Key_A: "left", Qt.Key.Key_Left: "left",
    Qt.Key.Key_D: "right", Qt.Key.Key_Right: "right",
    Qt.Key.Key_W: "zoom in", Qt.Key.Key_Up: "zoom in",
    Qt.Key.Key_S: "zoom out", Qt.Key.Key_Down: "zoom out",
    Qt.Key.Key_K: "slow", Qt.Key.Key_I: "fast", Qt.Key.Key_U: "reset",
    Qt.Key.Key_Tab: "switch", Qt.Key.Key_Backtab: "switch",
    Qt.Key.Key_Escape: "cancel", Qt.Key.Key_Space: "play", Qt.Key.Key_L: "loop",
    Qt.Key.Key_Return: "save", Qt.Key.Key_Enter: "save",
}
HINTS = [("Tab", "other marker"), ("A D", "move"), ("W S", "zoom"),
         ("Space", "play"), ("Enter", "save"), ("L", "loop"), ("K I", "slow, fast"),
         ("I+U", "reset"),
         ("Ctrl+Q", "quit")]
HINTS_PLAYING = [("Space", "stop"), ("L", "loop"), ("Tab", "other marker"), ("W S", "zoom"),
                 ("K I", "slow, fast"), ("Ctrl+Q", "quit")]

BACKGROUND, BAR = QColor("#14171b"), QColor("#1c2025")
LANE, LANE_OUTSIDE = QColor("#191d22"), QColor("#0f1215")
LANE_EDGE = QColor("#5a6570")
WAVE, WAVE_OUTSIDE = QColor("#6fb7e8"), QColor("#38464f")
ZERO_LINE = QColor("#39424b")
TEXT, TEXT_DIM = QColor("#dfe4ea"), QColor("#98a2ad")
SELECTED, UNSELECTED = QColor("#ffb347"), QColor("#a9b2bc")
CURSOR, BOX, BOX_EDGE = QColor("#ffffff"), QColor("#262b31"), QColor("#4a525c")

LANE_GAP = 6  # between the boxes of the two channels
COVER_STEPS = 16  # shades between "outside the wave" and "inside", for smooth edges
SHIFT_STEPS = 15  # places a bar can have between two pixels
COVERED = COVER_STEPS * SHIFT_STEPS  # what _cover() says for a pixel inside the wave
LINE_STEP = 20  # the zero line has fewer shades, to fit in the numbers up to 255
OVERVIEW_H, FLAGS_H, STATUS_H, HINTS_H = 40, 24, 42, 32


def shades(back: QColor, front: QColor) -> list[int]:
    """The colour of each number in a waveform picture: from `back` to `front` for
    those of _cover(), then from the zero line to `front`."""
    def mix(under: QColor, share: float) -> int:
        return QColor(*(round(u + (f - u) * share) for u, f in zip(
            under.getRgb()[:3], front.getRgb()[:3], strict=True))).rgb()
    return ([mix(back, step / COVERED) for step in range(COVERED + 1)]
            + [mix(ZERO_LINE, step * LINE_STEP / COVERED)
               for step in range(COVERED // LINE_STEP + 1)])


# Outside the slice, then inside.
LANE_SHADES = shades(LANE_OUTSIDE, WAVE_OUTSIDE), shades(LANE, WAVE)
OVERVIEW_SHADES = shades(BAR, WAVE_OUTSIDE), shades(BAR, WAVE)


class Loader(QThread):
    """Reads the file in the background, so the window never freezes."""

    progress = Signal(float)
    failed = Signal(str)
    loaded = Signal()

    def __init__(self, recording: Recording, parent: QWidget) -> None:
        super().__init__(parent)
        self.recording = recording

    def run(self) -> None:
        try:
            self.recording.scan(self.progress.emit, self.isInterruptionRequested)
        except RecordingError as exc:
            self.failed.emit(str(exc))
        except Exception:  # noqa: BLE001 - or the window would wait forever
            traceback.print_exc()
            self.failed.emit(f"This file couldn't be read: {self.recording.path}")
        else:
            if not self.isInterruptionRequested():
                self.loaded.emit()


class Window(QWidget):
    def __init__(self, recording: Recording, folder: Path) -> None:
        super().__init__()
        self.folder = folder  # the library, where samples go
        self.recording = recording
        self.selection: Selection | None = None  # None until the file is read
        self.view: View | None = None
        self.error: str | None = None  # why the file couldn't be read
        self.asking_reset = False
        self._loaded_share = 0.0
        self._held: set[int] = set()     # keys that are down
        self._moving: str | None = None  # "left" or "right"
        self._zooming: str | None = None  # "zoom in" or "zoom out"
        self._move_held = self._zoom_held = 0.0  # for how long, in seconds
        self._slack = 0.0  # how far outside its zone the marker may still be
        self._slide_from = self._slide_time = 0.0  # its first value, and since when
        self._last_tick = 0.0
        self._exact = 0.0                # position, with the part under one frame
        self._pictures: dict = {}        # waveforms already drawn, see _picture
        self.loop = False
        self.cursor: int | None = None  # where playback is or was stopped; None = at Start
        self._prepared: Prepared | None = None  # kept, to play it again at once
        self._player: Player | None = None      # only while playing
        # Asked for, but the slice isn't ready yet: (first frame, loop allowed, since when)
        self._waiting: tuple[int, bool, float] | None = None
        self._saver: Saver | None = None  # only while saving
        # Shown after saving until a key is pressed: (label, text) for each line
        self._recap: list[tuple[str, str]] = []
        self._notice = ""

        self.setWindowTitle(f"{recording.path.name} - scarve")
        # paintEvent fills the whole window, so Qt needn't fill it first.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(420, 260)
        self.resize(960, 480)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._timer = QTimer(self, timerType=Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._on_timer)
        self._cpu = CpuMeter()
        self._usage = ""
        self._usage_timer = QTimer(self, interval=USAGE_MS)
        self._usage_timer.timeout.connect(self._refresh_usage)
        self._usage_timer.start()
        self._play_timer = QTimer(self, timerType=Qt.TimerType.PreciseTimer)
        self._play_timer.timeout.connect(self._follow_playback)
        self._notice_timer = QTimer(self, singleShot=True)
        self._notice_timer.timeout.connect(self._clear_notice)
        self._save_timer = QTimer(self, interval=SAVE_MS)
        self._save_timer.timeout.connect(self._follow_saving)
        self._known_tags = KnownTags(folder)
        self.panel = SavePanel(self, self._known_tags)
        self.panel.submitted.connect(self._save)
        self.panel.cancelled.connect(self._cancel_saving)
        self.loader = Loader(recording, self)
        self.loader.progress.connect(self._on_progress)
        self.loader.failed.connect(self._on_failed)
        self.loader.loaded.connect(self._on_loaded)
        self.loader.start()

    # ---- loading -------------------------------------------------------

    def _on_progress(self, share: float) -> None:
        self._loaded_share = share
        self.update()  # asks Qt to call paintEvent soon

    def _on_failed(self, message: str) -> None:
        self.error = message
        self.close()

    def _on_loaded(self) -> None:
        self.selection = Selection(self.recording.length)
        self.view = View(self.recording.length)
        self.update()

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._usage_timer.stop()
        self._stop_playing()
        if self._saver:  # finish it: they asked for it before quitting
            self.hide()
            self._saver.wait()
            self._follow_saving()
        if self._prepared:
            self._prepared.close()
            self._prepared = None
        self.loader.requestInterruption()
        self.loader.wait()
        super().closeEvent(event)

    # ---- keyboard ------------------------------------------------------

    def event(self, event) -> bool:
        # Qt normally keeps Tab for itself, to go from one field to the next.
        if (event.type() == event.Type.KeyPress
                and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)):
            self.keyPressEvent(event)
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.isAutoRepeat():  # a held key "types" again and again
            return
        action = KEYS.get(event.key())
        if self._recap:  # read: this key hides it, and does its usual work too...
            self._recap = []
            self.update()
            if action == "save":  # ...except Enter, or it would open the panel again
                return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_Q:
                self.close()
            if action != "play":
                return
        if self.panel.isVisible():  # keys its fields had no use for
            return
        if action is None or self.selection is None:
            return
        self._held.add(event.key())
        if self.asking_reset:
            if action == "slow":
                self.selection.reset()
                self.cursor = None
                self.view.show_all()
            if action in ("slow", "cancel"):
                self.asking_reset = False
        elif action == "loop":
            self.loop = not self.loop
            if self._player and self._player.can_loop:
                self._player.loop = self.loop
        elif self.playing and action in ("play", "cancel"):
            self._stop_playing()
        elif action == "play":
            self._play(event.modifiers())
        elif action == "save":
            self._ask_name()
        elif self.playing and (action in ("left", "right") or (
                self._is_held("fast") and self._is_held("reset"))):
            self._say("Playing: Space or Esc to stop" if self._player
                      else "Preparing the sound: Space or Esc to cancel")
        elif self._is_held("fast") and self._is_held("reset"):
            self._stop()
            self.asking_reset = True
        elif action in ("left", "right"):
            self._start_moving(action)
        elif action in ("zoom in", "zoom out"):
            self._start_zooming(action)
        elif action == "switch":
            self._moving = None
            self.selection.switch()
            self._slack = 0.0
            self.view.show(self.selection.position, self.selection.selected)
            if self._zooming:  # still held: carry on from here, without a jump
                self._keep_place()
        self.update()

    def keyReleaseEvent(self, event) -> None:
        if event.isAutoRepeat():
            return
        self._held.discard(event.key())
        if self._moving and not self._is_held(self._moving):
            other = "left" if self._moving == "right" else "right"
            self._moving = None
            if self._is_held(other) and not self.playing:  # both were down: carry on
                self._start_moving(other)
        if self._zooming and not self._is_held(self._zooming):
            other = "zoom in" if self._zooming == "zoom out" else "zoom out"
            self._zooming = None
            if self._is_held(other):
                self._start_zooming(other)
        self._stop_timer_if_done()
        self.update()

    def focusOutEvent(self, event) -> None:
        # Another window gets the keyboard now, so we won't be told when the
        # keys are let go. Without this the marker would keep running.
        self._held.clear()
        self._stop()
        super().focusOutEvent(event)

    def focusInEvent(self, event) -> None:
        if self.panel.isVisible():  # a click beside the panel: keep typing in it
            self.panel.name.setFocus()
        super().focusInEvent(event)

    def resizeEvent(self, event) -> None:
        self.panel.place()
        super().resizeEvent(event)

    def _is_held(self, action: str) -> bool:
        return any(KEYS.get(key) == action for key in self._held)

    def _pick(self, normal: float, slow: float, fast: float) -> float:
        """The value to use now, depending on whether K or I is down."""
        if self._is_held("slow"):
            return slow
        return fast if self._is_held("fast") else normal

    # ---- playing -----------------------------------------------------------

    @property
    def playing(self) -> bool:
        """Also while the slice is being prepared: the markers can't move."""
        return bool(self._player or self._waiting)

    def _play(self, modifiers) -> None:
        start, end = self.selection.start, self.selection.end
        origin, can_loop = start, True
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            origin = max(start, end - round(LAST_SECONDS * self.recording.rate))
            can_loop = False
        elif modifiers & Qt.KeyboardModifier.ShiftModifier and self.cursor is not None:
            origin = self.cursor
        self._moving = None
        self._clear_notice()
        self._prepare()
        self.cursor = origin
        self._waiting = origin, can_loop, time.monotonic()
        self._play_timer.start(self._picture_ms())
        self._follow_playback()

    def _prepare(self) -> Prepared:
        """The sound between the markers, prepared again only if they moved."""
        old, wanted = self._prepared, (self.selection.start, self.selection.end)
        if not old or old.error or (old.start, old.end) != wanted:
            if old:
                old.close()  # first, to free its disk space
            self._prepared = Prepared(self.recording, *wanted)
        return self._prepared

    def _follow_playback(self) -> None:
        """Called for every new picture: see how the sound is doing."""
        if self._waiting:
            origin, can_loop, _ = self._waiting
            if self._prepared.error:
                self._say(self._prepared.error, ERROR_MS)
                self._stop_playing()
            elif self._prepared.ready:
                self._waiting = None
                self._player = Player(self._prepared, origin, self.loop, can_loop)
        elif self._player and self._player.finished:
            error, detail = self._player.error, self._player.detail
            self._stop_playing()
            if error:
                print(detail, file=sys.stderr)  # the technical part, for the terminal
                self._say(error, ERROR_MS)
            else:
                self.cursor = None  # played to the end: back to Start
        elif self._player:
            self._move_cursor(self._player.position)
            return
        self.update()

    def _move_cursor(self, position: int) -> None:
        """Redraw only a strip around the old and the new place: much less work."""
        height = self.height() - STATUS_H - HINTS_H
        for place in (self.cursor, position):
            self.update(QRect(int(self._x(place)) - 2, OVERVIEW_H, 5, height - OVERVIEW_H))
            small = place * self.width() / self.recording.length
            self.update(QRect(int(small) - 2, 0, 6, OVERVIEW_H))
        self.cursor = position

    def _stop_playing(self) -> None:
        self._play_timer.stop()
        if self._waiting and not self._prepared.ready:
            self._prepared.close()
            self._prepared = None
        self._waiting = None
        if self._player:
            self.cursor = self._player.position
            self._player.stop()
            self._player = None
            self._clear_notice()

    def _say(self, text: str, ms: int = NOTICE_MS) -> None:
        """Show a message in the window for a moment."""
        self._notice = text
        self._notice_timer.start(ms)
        self.update()

    def _clear_notice(self) -> None:
        self._notice = ""
        self._notice_timer.stop()
        self.update()

    # ---- saving ------------------------------------------------------------

    def _ask_name(self) -> None:
        self._stop_playing()
        self._stop()
        self._held.clear()
        start, rate = self.selection.start, self.recording.rate
        self.panel.open(f"Save this sample ({(self.selection.end - start) / rate:.3f} s)",
                        default_name(self.recording.path, start / rate))

    def _save(self, name: str, tags: list) -> None:
        if not name:  # everything was deleted: same as not touching it
            name = default_name(self.recording.path,
                                self.selection.start / self.recording.rate)
        self._saver = Saver(self._prepare(), self.folder, name, tags)
        self.panel.saving(0)
        self._save_timer.start()

    def _follow_saving(self) -> None:
        saver = self._saver
        if not saver.finished:
            self.panel.saving(saver.progress)
            return
        self._save_timer.stop()
        self._saver = None
        if saver.error:
            self.panel.ready(saver.error)
            if saver.detail:
                print(saver.detail, file=sys.stderr)
            if not self.isVisible():  # quitting: the terminal is all that is left
                print(f"The sample wasn't saved. {saver.error}", file=sys.stderr)
            return
        self._known_tags.add(saver.tags)
        self._close_panel()
        home, library = str(Path.home()), str(self.folder)
        if library.startswith(home + "/"):
            library = "~" + library[len(home):]
        self._recap = [("Library", library), ("Name", saver.path.name),
                       ("Tags", ", ".join(saver.tags) or "none")]
        if not saver.linked:
            print(saver.detail, file=sys.stderr)
            note = "this disk can't hold the tag folders, the sample is only in \"all\""
            self._recap.append(("Note", note))
        for tag in saver.blocked:
            self._recap.append(("Note", f'no folder for "{tag}": a file has that name'))

    def _cancel_saving(self) -> None:
        if not self._saver:
            self._close_panel()
            return
        self._saver.cancel()
        if self._saver.path:  # too late, it was just done
            self._follow_saving()
            return
        self._save_timer.stop()
        self._saver = None
        self.panel.ready()  # what was typed is still there

    def _close_panel(self) -> None:
        self.panel.hide()
        self.setFocus()
        self.update()

    # ---- moving the selected marker, and zooming ---------------------------

    def _speed(self) -> float:
        return self._pick(1.0, SLOW, FAST)

    def _start_moving(self, direction: str) -> None:
        self._exact = float(self.selection.position)
        self._moving = direction
        self._move_held = 0.0
        self._keep_place()
        # Move at once by one pixel (at least one frame), so a tap does something.
        pixel = self.view.span / max(1, self.width())
        self._move_by(max(1.0, pixel * self._speed()))
        self._start_timer()

    def _start_zooming(self, direction: str) -> None:
        self._zooming = direction
        self._zoom_held = 0.0
        self._keep_place()
        self._zoom_by(self._pick(ZOOM, ZOOM_SLOW, ZOOM_FAST))
        self._start_timer()

    def _start_timer(self) -> None:
        if not self._timer.isActive():
            self._last_tick = time.monotonic()
            self._timer.start(self._picture_ms())

    def _picture_ms(self) -> int:
        """Time between two pictures. Asked each time: the window may have been
        moved to another screen."""
        if self._moving and self._is_held("slow") and not (self._zooming or self._slack):
            return int(1000 / SLOW_PICTURES)
        rate = max(30.0, min(MAX_PICTURES, self.screen().refreshRate()))
        return int(1000 / rate)

    def _on_timer(self) -> None:
        now = time.monotonic()
        # After a hiccup, don't jump to catch up.
        self.tick(min(0.05, now - self._last_tick))
        self._last_tick = now
        wanted = self._picture_ms()  # K may have been pressed or let go
        if self._timer.isActive() and self._timer.interval() != wanted:
            self._timer.setInterval(wanted)

    def tick(self, elapsed: float) -> None:
        """Move, zoom and scroll by as much as `elapsed` seconds call for."""
        if not self._busy():
            return
        self._slide(elapsed)
        if self._zooming:
            self._zoom_held += elapsed
            if self._zoom_held > ZOOM_PAUSE_SECONDS:
                rate = self._pick(ZOOM_RATE, ZOOM_RATE_SLOW, ZOOM_RATE_FAST)
                self._zoom_by(2 ** (rate * elapsed))
        if self._moving:
            self._move_held += elapsed
            ramp = min(1.0, self._move_held / RAMP_SECONDS)
            self._move_by(elapsed * ramp * self._speed() * self.view.span / CROSSING_SECONDS)
        self._follow()  # even if the key was let go, until the view has settled
        self._stop_timer_if_done()

    def _keep_place(self) -> None:
        """Avoid a jump when a key goes down while the marker is out of its zone
        (after Tab, for example): allow it there, then less and less in _slide()."""
        misplaced = self._misplaced()
        if misplaced > self._slack:
            self._slack = self._slide_from = misplaced
            self._slide_time = 0.0

    def _shown(self, marker: str) -> float:
        """Where to draw a marker, and what the view follows. While it moves, that
        is between two frames, or everything would hop from frame to frame."""
        if self._moving and marker == self.selection.selected:
            return self._exact
        return self.selection.start if marker == "start" else self.selection.end

    def _misplaced(self) -> float:
        selected = self.selection.selected
        return self.view.misplaced(self._shown(selected), selected)

    def _slide(self, elapsed: float) -> None:
        """Bring the marker back to its zone: slowly, then faster, then slowly."""
        if not self._slack:
            return
        self._slide_time += elapsed
        done = min(1.0, self._slide_time / SLIDE_SECONDS)
        self._slack = self._slide_from * (1 - done * done * (3 - 2 * done))
        if not self._misplaced():  # it is there already, by its own movement
            self._slack = 0.0

    def _follow(self) -> None:
        selected = self.selection.selected
        self.view.follow(self._shown(selected), selected, self._slack)
        # The bar at the bottom doesn't change, and its texts are slow to draw.
        self.update(QRect(0, 0, self.width(), self.height() - HINTS_H))

    def _stop_timer_if_done(self) -> None:
        if not self._busy():
            self._timer.stop()

    def _busy(self) -> bool:
        return bool(self._moving or self._zooming or self._slack)

    def _zoom_by(self, factor: float) -> None:
        if self._zooming == "zoom out":
            factor = 1 / factor
        self.view.zoom(factor, self._shown(self.selection.selected))
        self._follow()

    def _move_by(self, frames: float) -> None:
        low, high = self.selection.limits
        sign = 1 if self._moving == "right" else -1
        self._exact = max(low, min(high, self._exact + sign * frames))
        self.selection.move_to(round(self._exact))
        if self.cursor is not None and not (
                self.selection.start <= self.cursor < self.selection.end):
            self.cursor = None
        self._follow()

    def _stop(self) -> None:
        self._moving = self._zooming = None
        self._slack = 0.0
        self._timer.stop()

    # ---- drawing ---------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # One more than needed: at 125%, the window can end in the middle of a pixel.
        painter.fillRect(self.rect().adjusted(0, 0, 1, 1), BACKGROUND)
        width, height = self.width(), self.height()
        if self.selection is None:
            painter.setPen(TEXT_DIM)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             f"Reading the recording... {self._loaded_share:.0%}")
            self._draw_bottom(painter, QRectF(0, height - HINTS_H, width, HINTS_H), [])
            return
        waves = QRectF(0, OVERVIEW_H + FLAGS_H, width,
                       height - OVERVIEW_H - FLAGS_H - STATUS_H - HINTS_H)
        self._draw_overview(painter, QRectF(0, 0, width, OVERVIEW_H))
        self._draw_waves(painter, waves)
        self._draw_markers(painter, waves)
        self._draw_status(painter, QRectF(0, waves.bottom(), width, STATUS_H))
        if event.rect().bottom() >= height - HINTS_H:
            self._draw_bottom(painter, QRectF(0, height - HINTS_H, width, HINTS_H),
                              HINTS_PLAYING if self.playing else HINTS)
        self._draw_messages(painter, waves)
        if self.asking_reset:
            self._draw_question(painter, waves)
        elif self._recap:
            self._draw_recap(painter, waves)

    def _x(self, position: float) -> float:
        return (position - self.view.left) / self.view.span * self.width()

    def _draw_overview(self, painter: QPainter, area: QRectF) -> None:
        """The whole recording, with a frame around the visible part."""
        scale = area.width() / self.recording.length
        self._draw_wave(painter, area, None, 0, self.recording.length,
                        self.selection.start * scale, self.selection.end * scale)
        if self.view.span < self.recording.length:
            frame = QRectF(self.view.left * scale, 1.5,
                           max(5.0, self.view.span * scale), area.height() - 3)
            frame.moveRight(min(frame.right(), area.right() - 1))
            painter.setPen(QPen(TEXT, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(frame)
        if self.cursor is not None:
            painter.fillRect(QRectF(self.cursor * scale, 0, 1.5, area.height()), CURSOR)

    def _draw_waves(self, painter: QPainter, area: QRectF) -> None:
        """One box per channel. Its top and bottom edges are the loudest level a
        file can hold, so the height of the wave shows its real level."""
        start, end = self._x(self._shown("start")), self._x(self._shown("end"))
        count = self.recording.channels
        height = (area.height() - LANE_GAP * (count - 1)) // count
        for channel in range(count):
            lane = QRectF(0, area.top() + channel * (height + LANE_GAP), area.width(), height)
            self._draw_wave(painter, lane, channel, self.view.left, self.view.span, start, end)
            painter.setPen(QPen(LANE_EDGE, 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(lane.adjusted(0.5, 0.5, -0.5, -0.5))
            if count == 2:
                painter.setPen(TEXT_DIM)
                painter.drawText(QPointF(8, lane.top() + 17), "LR"[channel])

    def _draw_wave(self, painter, area: QRectF, channel: int | None,
                   left: float, span: float, start: float, end: float) -> None:
        """The wave and what is behind it: bright from x=start to x=end, dim outside."""
        for x, image in self._picture(area, channel, left, span, start, end):
            painter.drawImage(QPointF(x, area.top()), image)
        if channel is not None and area.width() / span >= 6:
            self._draw_dots(painter, area, channel, left, span, start, end)

    def _draw_dots(self, painter, area, channel, left, span, start, end) -> None:
        """Zoomed in so far that each frame can be seen: mark them."""
        first, step = int(left), area.width() / span
        values = self.recording.samples(first, int(left + span) + 2)[:, channel]
        middle, half = area.center().y(), area.height() / 2
        for i, value in enumerate(values.tolist()):
            x = (first + i - left) * step
            colour = WAVE if start <= x < end else WAVE_OUTSIDE
            painter.setPen(QPen(colour, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPoint(QPointF(x, middle - max(-1.0, min(1.0, value)) * half))

    def _picture(self, area, channel, left, span, start, end) -> list[tuple[float, QImage]]:
        """The waveform: one vertical bar per pixel, from lowest to highest value.

        It is cut at the markers, in up to 3 images, given with their x. They are
        solid (box, zero line and wave together), so that each pixel is painted
        only once. While playing, the same ones are used again, so they are kept.
        (Qt could join the values with a line itself, but that took up to a second
        for loud, noisy sounds.)
        """
        ratio = self.devicePixelRatioF()  # 2.0 on a "200%" screen
        width, height = round(area.width() * ratio), max(1, round(area.height() * ratio))
        key = (left, span, width, height)
        if self._busy() and ratio >= 2 and self._pictures.get(channel, (None,))[0] != key:
            # Scrolling or zooming on a very sharp screen: draw half the pixels, to
            # stay smooth. It gets sharp again when the movement stops. Exactly
            # half: at 125%, only some pixels would be doubled, which would shake.
            ratio /= 2
            width, height = round(area.width() * ratio), max(1, round(area.height() * ratio))
            key = (left, span, width, height)
        if self._pictures.get(channel, (None,))[0] != key:
            cover = self._cover(channel, left, span, width, height, ratio)
            if channel is not None:
                line, thick = round((height - ratio) / 2), max(1, round(ratio))
                cover[line:line + thick] = COVERED + 1 + cover[line:line + thick] // LINE_STEP
            self._pictures[channel] = (key, cover, {})
        _, cover, images = self._pictures[channel]
        x0, x1 = (max(0, min(width, round(x * ratio))) for x in (start, end))
        if (x0, x1) not in images:
            images.clear()
            images[x0, x1] = made = []
            outside, inside = OVERVIEW_SHADES if channel is None else LANE_SHADES
            for first, last, table in ((0, x0, outside), (x0, x1, inside), (x1, width, outside)):
                if first == last:
                    continue
                # `cover` holds numbers. The table tells Qt which colour each one is.
                part = np.ascontiguousarray(cover[:, first:last])
                image = QImage(part.data, last - first, height, last - first,
                               QImage.Format.Format_Indexed8)
                image.setColorTable(table)
                image = image.convertToFormat(QImage.Format.Format_RGB32)  # also copies it
                image.setDevicePixelRatio(ratio)
                made.append((first / ratio, image))
        return images[x0, x1]

    def _cover(self, channel, left, span, width, height, ratio) -> np.ndarray:
        """How much of each pixel the waveform covers, from 0 to COVERED.

        Heights are counted in steps, as small whole numbers: 4 times faster
        than decimal ones, and this runs for every picture while scrolling.
        """
        # int16 stops at 32767, which a window over 2000 pixels tall can exceed.
        whole = np.int16 if height < 2000 else np.int32
        # The bars always cover the same pieces of sound (see columns()), so they
        # are rarely exactly on a pixel. Draw one bar more, and share each between
        # two pixels: hopping from pixel to pixel instead would look like shaking.
        step = span / width
        first = int(left / step)
        shift = round((left / step - first) * SHIFT_STEPS) if step >= 1 else 0
        if shift:
            low, high = self.recording.columns(first * step, span + step, width + 1)
        else:
            low, high = self.recording.columns(left, span, width)
        if channel is None:  # the overview shows both channels together
            low, high = low.min(axis=1), high.max(axis=1)
        else:
            low, high = low[:, channel], high[:, channel]
            # Make each bar touch the next one, or steep waves show gaps.
            low, high = (np.minimum(low, np.append(high[1:], high[-1])),
                         np.maximum(high, np.append(low[1:], low[-1])))
        middle = half = height / 2
        thick = 0.8 * ratio  # half the thickness of the line in silence
        top = (middle - np.clip(high, -1, 1) * half - thick) * COVER_STEPS
        bottom = (middle - np.clip(low, -1, 1) * half + thick) * COVER_STEPS
        top, bottom = top.astype(whole), bottom.astype(whole)
        # Only the rows that the waveform reaches: the others stay empty.
        y0 = max(0, int(top.min()) // COVER_STEPS)
        y1 = min(height, int(bottom.max()) // COVER_STEPS + 1)
        rows = (np.arange(y0, y1, dtype=whole) * COVER_STEPS)[:, None]
        cover = np.minimum(rows + COVER_STEPS, bottom)
        cover -= np.maximum(rows, top)
        cover = np.maximum(cover, 0, out=cover).astype(np.uint8)  # small numbers: faster
        if shift:
            cover = cover[:, :-1] * np.uint8(SHIFT_STEPS - shift) + cover[:, 1:] * np.uint8(shift)
        else:
            cover *= np.uint8(SHIFT_STEPS)
        picture = np.zeros((height, width), np.uint8)
        picture[y0:y1] = cover
        return picture

    def _draw_markers(self, painter: QPainter, waves: QRectF) -> None:
        markers = [("start", "Start", self._shown("start")), ("end", "End", self._shown("end"))]
        markers.sort(key=lambda marker: marker[0] == self.selection.selected)  # selected on top
        painter.setFont(self._font(12, bold=True))
        for name, label, position in markers:
            x = self._x(position)
            if not -1 <= x <= self.width() + 1:
                continue
            selected = name == self.selection.selected
            colour, thick = (SELECTED, 2.5) if selected else (UNSELECTED, 1.2)
            line = min(max(0.0, x - thick / 2), self.width() - thick)
            painter.fillRect(QRectF(line, waves.top() - FLAGS_H + 3, thick,
                                    waves.height() + FLAGS_H - 3), colour)
            # Flags sit outside the slice, or inside when there is no room.
            wide = painter.fontMetrics().horizontalAdvance(label) + 14
            flag_x = x - wide if name == "start" else x
            if flag_x < 0:
                flag_x = x
            elif flag_x + wide > self.width():
                flag_x = x - wide
            flag = QRectF(flag_x, waves.top() - FLAGS_H + 3, wide, FLAGS_H - 5)
            painter.setPen(QPen(colour, 1))
            painter.setBrush(colour if selected else BACKGROUND)
            painter.drawRect(flag)
            painter.setPen(BACKGROUND if selected else colour)
            painter.drawText(flag, Qt.AlignmentFlag.AlignCenter, label)
        if self.cursor is not None:
            painter.fillRect(QRectF(self._x(self.cursor) - 0.75, waves.top(), 1.5,
                                    waves.height()), CURSOR)

    def _draw_status(self, painter: QPainter, area: QRectF) -> None:
        rate, chosen = self.recording.rate, self.selection.selected
        length = (self.selection.end - self.selection.start) / rate
        parts = [("Start", clock(self.selection.start / rate), chosen == "start"),
                 ("End", clock(self.selection.end / rate), chosen == "end"),
                 ("Length", f"{length:.3f} s", False)]
        x = 16.0
        for label, value, selected in parts:
            x = self._text(painter, x, area, label, SELECTED if selected else TEXT_DIM, 14, selected)
            x = self._text(painter, x + 6, area, value, SELECTED if selected else TEXT, 14, selected)
            x += 26
        if self.recording.cut_short:
            self._text(painter, x, area, "This file is damaged: its end is missing", SELECTED, 13)

    def _refresh_usage(self) -> None:
        self._usage = f"CPU {self._cpu.read():.0%}   RAM {human(used_ram())}"
        self.update()

    def _draw_bottom(self, painter: QPainter, area: QRectF, hints: list) -> None:
        """The keys on the left, the CPU and RAM in use on the right."""
        painter.fillRect(area, BAR)
        usage_wide = QFontMetricsF(self._font(12)).horizontalAdvance(self._usage)
        self._text(painter, area.width() - usage_wide - 16, area, self._usage, TEXT_DIM, 12)
        room = area.width() - usage_wide - 32
        x = 16.0
        for key, meaning in hints:
            wide = QFontMetricsF(self._font(12, bold=True)).horizontalAdvance(key + meaning)
            if x + wide + 5 > room:  # a narrow window: only whole hints
                break
            x = self._text(painter, x, area, key, TEXT, 12, bold=True)
            x = self._text(painter, x + 5, area, meaning, TEXT_DIM, 12) + 18

    def _draw_messages(self, painter: QPainter, waves: QRectF) -> None:
        """"Loop on" or "Loop off" in the top right corner, anything else at the bottom."""
        self._draw_label(painter, "Loop on" if self.loop else "Loop off",
                         SELECTED if self.loop else TEXT_DIM,
                         right=waves.right() - 8, top=waves.top() + 6)
        text = self._notice
        if not text and self._waiting and time.monotonic() - self._waiting[2] > 0.3:
            text = f"Preparing the sound: {self._prepared.progress:.0%} (Esc to cancel)"
        if text:
            self._draw_label(painter, text, TEXT, top=waves.bottom() - 34)

    def _draw_label(self, painter, text: str, colour: QColor, top: float,
                    right: float | None = None) -> None:
        """A small box, against `right` or else in the middle of the window."""
        metrics = QFontMetricsF(self._font(13))
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, self.width() - 40)
        box = QRectF(0, top, metrics.horizontalAdvance(text) + 20, 26)
        if right is None:
            box.moveLeft((self.width() - box.width()) / 2)
        else:
            box.moveRight(right)
        painter.setPen(QPen(BOX_EDGE, 1))
        painter.setBrush(BOX)
        painter.drawRoundedRect(box, 5, 5)
        self._text(painter, box.left() + 10, box, text, colour, 13)

    def _draw_question(self, painter: QPainter, waves: QRectF) -> None:
        box = QRectF(0, 0, 380, 112)
        box.moveCenter(QPointF(self.width() / 2, max(60.0, waves.center().y())))
        painter.setPen(QPen(BOX_EDGE, 1))
        painter.setBrush(BOX)
        painter.drawRoundedRect(box, 6, 6)
        line = QRectF(box.left(), box.top() + 10, box.width(), 30)
        x = box.left() + 22
        self._text(painter, x, line, "Reset Start and End?", TEXT, 15, bold=True)
        self._text(painter, x, line.translated(0, 30),
                   "They go back to the two ends of the recording.", TEXT, 13)
        line.translate(0, 60)
        for key, meaning in (("K", "reset"), ("Esc", "keep them")):
            x = self._text(painter, x, line, key, TEXT, 13, bold=True)
            x = self._text(painter, x + 5, line, meaning, TEXT_DIM, 13) + 20

    def _draw_recap(self, painter: QPainter, waves: QRectF) -> None:
        metrics = QFontMetricsF(self._font(13))
        label_wide = max(metrics.horizontalAdvance(label) for label, _ in self._recap) + 14
        room = self.width() - 60 - label_wide
        # Too long: cut a path in the middle, its two ends say more.
        lines = [(label, metrics.elidedText(
            text, Qt.TextElideMode.ElideMiddle if label == "Library"
            else Qt.TextElideMode.ElideRight, room)) for label, text in self._recap]
        wide = max(metrics.horizontalAdvance(text) for _, text in lines) + label_wide
        box = QRectF(0, 0, max(220.0, wide + 44), 24 * len(lines) + 52)
        box.moveCenter(QPointF(self.width() / 2, max(60.0, waves.center().y())))
        painter.setPen(QPen(BOX_EDGE, 1))
        painter.setBrush(BOX)
        painter.drawRoundedRect(box, 6, 6)
        line = QRectF(box.left(), box.top() + 10, box.width(), 26)
        x = box.left() + 22
        self._text(painter, x, line, "Sample saved", TEXT, 15, bold=True)
        line.translate(0, 28)
        for label, text in lines:
            self._text(painter, x, line, label, TEXT_DIM, 13)
            self._text(painter, x + label_wide, line, text, TEXT, 13)
            line.translate(0, 24)

    def _font(self, size: int, bold: bool = False) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(size)
        font.setBold(bold)
        return font

    def _text(self, painter, x: float, area: QRectF, text: str, colour: QColor,
              size: int, bold: bool = False) -> float:
        """Write on one line, centred vertically in area. Return where it ends."""
        painter.setFont(self._font(size, bold))
        painter.setPen(colour)
        wide = painter.fontMetrics().horizontalAdvance(text)
        painter.drawText(QRectF(x, area.top(), wide + 2, area.height()),
                         Qt.AlignmentFlag.AlignVCenter, text)
        return x + wide
