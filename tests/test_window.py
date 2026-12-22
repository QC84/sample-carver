"""Real key events on a real window, drawn in memory. Time is simulated:
the tests stop the window's timer and call tick() themselves."""

import re
import time

import numpy as np
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from scarve.recording import Recording
from scarve.window import Window, clock

Key = Qt.Key


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def open_window(app, make_file, tmp_path):
    windows = []

    def open_(path=None):
        folder = tmp_path / "library"
        (folder / "all").mkdir(parents=True, exist_ok=True)
        window = Window(Recording(path or make_file()), folder)
        windows.append(window)
        window.show()
        deadline = time.monotonic() + 5
        while not (window.selection or window.error):
            assert time.monotonic() < deadline, "the file was never read"
            QTest.qWait(5)  # lets Qt deliver the loader's signals
        window._timer.timeout.disconnect()
        return window
    yield open_
    for window in windows:
        window.close()


def hold(window, key, seconds):
    """Press a key and let `seconds` go by, skipping the slow start of a move."""
    QTest.keyPress(window, key)
    window._move_held = 1.0
    for _ in range(round(seconds * 50)):
        window.tick(0.02)


def test_holding_moves_and_speeds_differ(open_window):
    window = open_window()
    moved = {}
    for name, speed_key in (("slow", Key.Key_K), ("normal", None), ("fast", Key.Key_I)):
        window.selection.reset()
        if speed_key:
            QTest.keyPress(window, speed_key)
        hold(window, Key.Key_D, 0.4)
        moved[name] = window.selection.start
        QTest.keyRelease(window, Key.Key_D)
        if speed_key:
            QTest.keyRelease(window, speed_key)
    assert moved["normal"] == pytest.approx(9600, rel=0.05)  # 0.4 s of the 4 s crossing
    assert moved["slow"] == pytest.approx(960, rel=0.1)
    assert moved["fast"] == pytest.approx(38400, rel=0.05)


def test_arrows_do_the_same_as_letters(open_window):
    window = open_window()
    hold(window, Key.Key_Right, 0.4)
    assert window.selection.start > 5000
    QTest.keyRelease(window, Key.Key_Right)
    QTest.keyClick(window, Key.Key_Up)
    assert window.view.span == 48000


def test_repeated_key_events_are_ignored(open_window):
    window = open_window()
    QTest.keyPress(window, Key.Key_W)
    repeat = QKeyEvent(QEvent.Type.KeyPress, Key.Key_W, Qt.KeyboardModifier.NoModifier, "w", True)
    QApplication.sendEvent(window, repeat)
    assert window.view.span == 48000  # one step of zoom, not two
    hold(window, Key.Key_D, 0.1)
    release = QKeyEvent(QEvent.Type.KeyRelease, Key.Key_D, Qt.KeyboardModifier.NoModifier, "d", True)
    QApplication.sendEvent(window, release)
    assert window._moving == "right"


def test_the_marker_stays_where_it_was_let_go(open_window):
    window = open_window()
    hold(window, Key.Key_D, 0.2)
    before = window.selection.start
    QTest.keyRelease(window, Key.Key_D)
    settle(window)
    assert window.selection.start == before
    assert not window._timer.isActive()


def test_tab_switches_and_start_cannot_pass_end(open_window):
    window = open_window()
    QTest.keyClick(window, Key.Key_Tab)
    assert window.selection.selected == "end"
    hold(window, Key.Key_A, 10)
    assert (window.selection.start, window.selection.end) == (0, 1)
    QTest.keyRelease(window, Key.Key_A)
    assert (window.selection.start, window.selection.end) == (0, 1)


def test_opposite_keys_the_last_one_wins(open_window):
    window = open_window()
    hold(window, Key.Key_D, 0.4)
    hold(window, Key.Key_A, 0.1)
    assert window._moving == "left"
    QTest.keyRelease(window, Key.Key_A)  # D is still down
    assert window._moving == "right"


def test_losing_the_keyboard_stops_the_marker(open_window):
    window = open_window()
    hold(window, Key.Key_D, 0.1)
    QApplication.sendEvent(window, QFocusEvent(QEvent.Type.FocusOut))
    assert window._moving is None and not window._timer.isActive() and not window._held


def settle(window):
    """Let the view finish sliding."""
    for _ in range(60):
        window.tick(0.02)


def share(window):
    return window.view.share(window.selection.position)


def test_start_stays_in_the_first_third_while_moving(open_window):
    window = open_window()
    for _ in range(3):
        QTest.keyClick(window, Key.Key_W)
    hold(window, Key.Key_D, 3)
    assert window.view.left > 0  # it did scroll
    assert share(window) == pytest.approx(1 / 3, abs=0.001)


def test_zooming_brings_the_marker_to_its_third(open_window):
    window = open_window()
    window.selection.move_to(60000)  # at 62% of the window, fully zoomed out
    hold(window, Key.Key_W, 1)
    assert share(window) == pytest.approx(1 / 3, abs=0.001)
    QTest.keyRelease(window, Key.Key_W)
    QTest.keyClick(window, Key.Key_Tab)
    hold(window, Key.Key_A, 3)
    assert share(window) >= 2 / 3 - 0.001


def test_tab_keeps_the_picture_still_if_the_marker_is_visible(open_window):
    window = open_window()
    window.selection.start, window.selection.end = 40000, 42000
    window.view.zoom(8, around=40000)
    window.view.follow(40000, "start")
    assert share(window) == pytest.approx(1 / 3)
    before = window.view.left
    QTest.keyClick(window, Key.Key_Tab)  # End is visible, near the middle
    settle(window)
    assert window.view.left == before
    # A tap moves the marker a little, and the view slides over without a jump.
    old = share(window)
    QTest.keyClick(window, Key.Key_D)
    assert share(window) == pytest.approx(old, abs=0.01)
    assert window._timer.isActive()  # still sliding, although the key is up
    settle(window)
    assert share(window) == pytest.approx(2 / 3, abs=0.001)
    assert not window._timer.isActive()


def test_the_view_starts_and_stops_sliding_gently(open_window):
    window = open_window()
    window.selection.start, window.selection.end = 40000, 42000
    window.view.zoom(8, around=40000)
    window.view.follow(40000, "start")
    QTest.keyClick(window, Key.Key_Tab)
    QTest.keyClick(window, Key.Key_D)
    places = [share(window)]
    while window._timer.isActive():
        window.tick(0.01)
        places.append(share(window))
    steps = np.diff(places)
    assert len(steps) == pytest.approx(70, abs=2)  # 0.7 s
    assert steps.min() >= -1e-9  # never back
    for gentle in (steps[:5], steps[-5:]):
        assert gentle.max() < 0.35 * steps.max()


def test_tab_while_zooming_does_not_jump(open_window):
    window = open_window()
    window.selection.start, window.selection.end = 40000, 41000
    window.view.zoom(8, around=40000)
    window.view.follow(40000, "start")
    hold(window, Key.Key_W, 0.1)
    old = window.view.share(41000)
    QTest.keyClick(window, Key.Key_Tab)
    window.tick(0.01)
    assert share(window) == pytest.approx(old, abs=0.03)


def test_tab_goes_to_a_marker_out_of_sight(open_window):
    window = open_window()
    window.selection.start, window.selection.end = 10000, 80000
    window.view.zoom(16, around=10000)
    QTest.keyClick(window, Key.Key_Tab)
    assert 2 / 3 - 0.001 <= share(window) <= 0.901


def test_a_tap_zooms_one_step(open_window):
    window = open_window()
    QTest.keyPress(window, Key.Key_K)
    QTest.keyClick(window, Key.Key_W)
    assert window.view.span == 96000 / 1.25
    QTest.keyRelease(window, Key.Key_K)
    QTest.keyPress(window, Key.Key_I)
    QTest.keyClick(window, Key.Key_W)
    assert window.view.span == 96000 / 1.25 / 8


def test_holding_zooms_once_pauses_then_zooms_smoothly(open_window):
    window = open_window()
    hold(window, Key.Key_W, 0.28)
    assert window.view.span == 48000  # one step, then the pause
    for _ in range(50):
        window.tick(0.02)
    after_a_second = window.view.span
    assert 48000 / after_a_second == pytest.approx(2 ** 3, rel=0.1)
    QTest.keyRelease(window, Key.Key_W)
    assert window._zooming is None and not window._timer.isActive()
    assert window.view.span == after_a_second
    hold(window, Key.Key_S, 5)
    assert window.view.span == 96000


def test_k_and_i_change_the_zoom_speed_while_zooming(open_window):
    window = open_window()
    hold(window, Key.Key_W, 0.4)
    ratios = {}
    for name, key in (("slow", Key.Key_K), ("fast", Key.Key_I)):
        QTest.keyPress(window, key)
        before = window.view.span
        for _ in range(10):
            window.tick(0.02)
        ratios[name] = before / window.view.span
        QTest.keyRelease(window, key)
    assert ratios["slow"] == pytest.approx(2 ** (0.75 * 0.2))
    assert ratios["fast"] == pytest.approx(2 ** (8 * 0.2))


def test_moving_and_zooming_at_the_same_time(open_window):
    window = open_window()
    hold(window, Key.Key_W, 0.4)
    hold(window, Key.Key_D, 0.4)
    assert window.selection.start > 0 and window.view.span < 48000
    QTest.keyRelease(window, Key.Key_W)
    span = window.view.span
    window.tick(0.02)
    assert window._moving == "right" and window.view.span == span
    QTest.keyRelease(window, Key.Key_D)
    settle(window)
    assert not window._timer.isActive()


def test_opposite_zoom_keys_the_last_one_wins(open_window):
    window = open_window()
    QTest.keyPress(window, Key.Key_W)
    QTest.keyPress(window, Key.Key_S)
    assert window._zooming == "zoom out"
    QTest.keyRelease(window, Key.Key_S)  # W is still down
    assert window._zooming == "zoom in"


def test_losing_the_keyboard_stops_the_zoom(open_window):
    window = open_window()
    hold(window, Key.Key_W, 0.4)
    QApplication.sendEvent(window, QFocusEvent(QEvent.Type.FocusOut))
    assert window._zooming is None and not window._timer.isActive()


def test_shows_cpu_and_ram(open_window):
    window = open_window()
    window._refresh_usage()
    assert re.fullmatch(r"CPU \d+%   RAM \d+ MB", window._usage)
    window.grab()


@pytest.mark.parametrize("first, second", [(Key.Key_I, Key.Key_U), (Key.Key_U, Key.Key_I)])
def test_reset_asks_first(open_window, first, second):
    window = open_window()
    window.selection.move_to(5000)
    QTest.keyClick(window, Key.Key_W)
    for answer in (Key.Key_Escape, Key.Key_K):
        QTest.keyPress(window, first)
        QTest.keyPress(window, second)
        QTest.keyRelease(window, first)
        QTest.keyRelease(window, second)
        assert window.asking_reset
        window.grab()  # the question can be drawn
        QTest.keyClick(window, Key.Key_D)  # other keys do nothing meanwhile
        assert window.selection.start == 5000
        QTest.keyClick(window, answer)
        assert not window.asking_reset
        assert window.selection.start == (5000 if answer == Key.Key_Escape else 0)
    assert window.view.span == 96000


def test_ctrl_q_closes(open_window):
    window = open_window()
    QTest.keyClick(window, Key.Key_Q)
    assert window.isVisible()
    QTest.keyClick(window, Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    assert not window.isVisible()


def test_draws_at_every_zoom_and_size(open_window, make_file):
    noise = np.random.default_rng(1).uniform(-1, 1, 70000)
    for path in (None, make_file("mono.wav", noise), make_file("tiny.wav", np.zeros((1, 2)))):
        window = open_window(path)
        for size in ((420, 260), (1600, 900)):
            window.resize(*size)
            for key in [Key.Key_W] * 15 + [Key.Key_Tab] + [Key.Key_S] * 15:
                QTest.keyClick(window, key)
                assert not window.grab().isNull()


@pytest.mark.parametrize("level, share_", [(1.0, 1.0), (0.5, 0.5), (0.1, 0.1)])
def test_the_height_of_the_wave_is_its_real_level(open_window, make_file, level, share_):
    square = np.where(np.arange(96000) // 50 % 2, level, -level)
    window = open_window(make_file("square.wav", square))
    cover = window._cover(0, 0.0, 96000.0, 400, 200, 1.0)
    rows = np.flatnonzero(cover[:, 200])
    assert len(rows) == pytest.approx(200 * share_, abs=3)


@pytest.mark.parametrize("height", [200, 2700, 4300])
def test_the_wave_is_right_in_a_very_tall_window(open_window, make_file, height):
    square = np.where(np.arange(96000) // 50 % 2, 0.5, -0.5)
    window = open_window(make_file("square.wav", square))
    cover = window._cover(0, 0.0, 96000.0, 400, height, 1.0)
    rows = np.flatnonzero(cover[:, 200])
    assert (rows[0], rows[-1]) == pytest.approx((height / 4, height * 3 / 4), abs=2)
    assert len(rows) == rows[-1] - rows[0] + 1  # no hole


def test_file_without_sound_closes_with_a_reason(open_window, make_file):
    window = open_window(make_file("none.wav", np.zeros((0, 2))))
    assert "no sound" in window.error
    assert not window.isVisible()


def test_an_unexpected_error_while_reading_closes_with_a_reason(open_window, monkeypatch, capfd):
    def fail(*args):
        raise ValueError("a surprise")
    monkeypatch.setattr(Recording, "scan", fail)
    window = open_window()
    assert "couldn't be read" in window.error and not window.isVisible()
    assert "a surprise" in capfd.readouterr().err


def test_clock():
    assert clock(72.5) == "1:12.500"
    assert clock(59.9996) == "1:00.000"
    assert clock(3600) == "60:00.000"


def test_loud_noise_is_drawn_quickly_at_every_zoom(open_window, make_file):
    # Found by measuring: letting Qt draw the line took 0.8 s per picture.
    noise = np.random.default_rng(1).uniform(-1, 1, (200000, 2))
    window = open_window(make_file("noise.wav", noise))
    window.resize(1600, 900)
    window.selection.move_to(100000)
    slowest = 0.0
    while window.view.span > 64:
        QTest.keyClick(window, Key.Key_W)
        started = time.perf_counter()
        window.grab()
        slowest = max(slowest, time.perf_counter() - started)
    assert slowest < 0.25  # normally about 0.01; generous for a busy machine


@pytest.mark.parametrize("step", [1.7, 40, 300.3])  # frames per pixel
def test_the_waveform_scrolls_evenly(open_window, make_file, step):
    # Found by Quentin: with K held, it hopped by whole pixels, so it shook.
    data = np.zeros(200000)
    data[100000] = 0.9  # a single peak
    window = open_window(make_file("peak.wav", data))
    places = []
    for picture in range(20):
        left = 100000 - (150 - 0.4 * picture) * step
        row = window._cover(0, left, 300 * step, 300, 100, 1.0)[25].astype(float)
        places.append(np.average(np.arange(300), weights=row))
    assert np.allclose(np.diff(places), -0.4, atol=0.1)


def test_zoomed_in_deep_the_view_scrolls_evenly_too(open_window):
    # A marker can only be on a frame, and frames are 15 pixels apart here.
    window = open_window()
    window.selection.move_to(40000)
    window.view.zoom(10000, around=40000)
    window.view.follow(40000, "start")
    QTest.keyPress(window, Key.Key_K)
    QTest.keyPress(window, Key.Key_D)
    window._move_held = 1.0
    lefts, markers = [], []
    for _ in range(100):
        window.tick(0.02)
        lefts.append(window.view.left)
        markers.append(window._x(window._shown("start")))
    window.grab()
    assert np.allclose(np.diff(lefts), 0.1 * 64 / 4 * 0.02)
    assert np.allclose(markers, window.width() / 3)
    left = window.view.left
    QTest.keyRelease(window, Key.Key_D)
    assert window.view.left == left
    assert window._shown("start") == window.selection.start  # on a frame again


@pytest.mark.parametrize("ratio, drawn", [(1.25, 1.25), (2.0, 1.0), (2.5, 1.25)])
def test_fewer_pixels_while_moving_only_if_they_double_exactly(open_window, monkeypatch,
                                                               ratio, drawn):
    window = open_window()
    monkeypatch.setattr(window, "devicePixelRatioF", lambda: ratio)
    QTest.keyClick(window, Key.Key_W)
    hold(window, Key.Key_D, 3)
    window.grab()
    assert window._pictures[0][0][2] == round(window.width() * drawn)


def test_sharp_again_after_scrolling(open_window, monkeypatch):
    window = open_window()
    monkeypatch.setattr(window, "devicePixelRatioF", lambda: 2.0)
    for _ in range(4):
        QTest.keyClick(window, Key.Key_W)
    hold(window, Key.Key_D, 5)  # long enough to scroll
    window.grab()
    assert window._pictures[0][0][2] == window.width()
    QTest.keyRelease(window, Key.Key_D)
    window.grab()
    assert window._pictures[0][0][2] == 2 * window.width()


@pytest.mark.parametrize("ratio", [1.0, 1.25, 2.0])
def test_colours_inside_and_outside_the_slice(open_window, make_file, monkeypatch, ratio):
    square = np.where(np.arange(96000) // 50 % 2, 0.5, -0.5)
    window = open_window(make_file("square.wav", square))
    monkeypatch.setattr(window, "devicePixelRatioF", lambda: ratio)
    window.selection.move_to(48000)  # Start, in the middle
    picture = window.grab().toImage()
    middle = 64 + (window.height() - 64 - 74) // 2
    for x, box, wave in ((200, "#0f1215", "#38464f"), (700, "#191d22", "#6fb7e8")):
        assert picture.pixelColor(x, 100).name() == box
        # The wave hides the zero line: no other colour in the middle.
        assert {picture.pixelColor(x, middle + y).name() for y in range(-9, 10)} == {wave}


def test_the_zero_line_shows_where_the_wave_is_not(open_window, make_file):
    window = open_window(make_file("high.wav", np.full(96000, 0.5)))
    window.grab()
    ((_, image),) = window._pictures[0][2][0, window.width()]
    middle = [image.pixelColor(300, y).name() for y in range(image.height())]
    assert middle.count("#39424b") == 1
    assert middle[round((image.height() - 1) / 2)] == "#39424b"


def test_the_bottom_bar_is_left_alone_while_a_marker_moves(open_window, monkeypatch):
    window, drawn = open_window(), []
    draw = window._draw_bottom
    monkeypatch.setattr(window, "_draw_bottom", lambda *args: (drawn.append(1), draw(*args)))
    QTest.keyPress(window, Key.Key_D)
    QApplication.processEvents()
    assert drawn  # a key can change the hints
    drawn.clear()
    for _ in range(5):
        window.tick(0.02)
        QApplication.processEvents()
    assert not drawn


def test_fewer_pictures_only_while_a_marker_moves_slowly(open_window, monkeypatch):
    window = open_window()
    monkeypatch.setattr(window.screen(), "refreshRate", lambda: 144.0, raising=False)
    slow, normal = 33, 16  # ms between two pictures

    def interval():
        window._on_timer()
        return window._timer.interval()
    hold(window, Key.Key_D, 1)  # the view has finished sliding
    assert interval() == normal
    QTest.keyPress(window, Key.Key_K)
    assert interval() == slow
    QTest.keyPress(window, Key.Key_W)  # zooming needs them all
    assert interval() == normal
    QTest.keyRelease(window, Key.Key_W)
    settle(window)
    assert interval() == slow
    QTest.keyRelease(window, Key.Key_K)
    assert interval() == normal


# ---- playing: real key events, with a made-up player ---------------------

class FakePlayer:
    def __init__(self, sound, origin, loop, can_loop):
        self.sound, self.origin, self.loop, self.can_loop = sound, origin, loop, can_loop
        self.position, self.finished, self.stopped = origin, False, False
        self.error, self.detail = None, ""

    def stop(self):
        self.stopped = True


@pytest.fixture
def play_window(open_window, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr("scarve.window.Player", FakePlayer)
    window = open_window()
    window.selection.start, window.selection.end = 10000, 90000
    return window


def play(window, modifiers=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(window, Key.Key_Space, modifiers)
    if window._prepared:
        window._prepared._thread.join()
    window._follow_playback()
    return window._player


def test_the_three_play_keys(play_window):
    window = play_window
    assert play(window).origin == 10000
    window._player.position = 30000
    window._follow_playback()
    window.grab()
    QTest.keyClick(window, Key.Key_Space)
    assert not window.playing and window.cursor == 30000
    assert play(window, Qt.KeyboardModifier.ShiftModifier).origin == 30000
    QTest.keyClick(window, Key.Key_Escape)
    window.selection.end = 95000
    window.loop = True
    player = play(window, Qt.KeyboardModifier.ControlModifier)
    assert player.origin == 10000 and not player.can_loop  # shorter than 2 s
    QTest.keyClick(window, Key.Key_Escape)
    window.recording.rate = 10000
    assert play(window, Qt.KeyboardModifier.ControlModifier).origin == 75000


@pytest.mark.parametrize("keys", [[Key.Key_A], [Key.Key_D], [Key.Key_I, Key.Key_U]])
def test_markers_are_locked_while_playing(play_window, keys):
    window = play_window
    play(window)
    for key in keys:
        QTest.keyPress(window, key)
    window.tick(0.05)
    assert window._notice == "Playing: Space or Esc to stop"
    window.grab()
    for key in keys:
        QTest.keyRelease(window, key)
    selection = window.selection
    assert (selection.start, selection.end, selection.selected) == (10000, 90000, "start")
    assert not window.asking_reset and window.playing
    QTest.keyClick(window, Key.Key_Space)
    assert not window._notice


def test_playing_stops_a_marker_that_is_moving(play_window):
    window = play_window
    hold(window, Key.Key_A, 0.1)
    hold(window, Key.Key_D, 0.1)
    play(window)
    start = window.selection.start
    window.tick(0.05)
    QTest.keyRelease(window, Key.Key_D)  # A is still down
    window.tick(0.05)
    assert window.selection.start == start


def test_tab_and_zoom_work_while_playing(play_window):
    play(play_window)
    QTest.keyClick(play_window, Key.Key_Tab)
    assert play_window.selection.selected == "end" and not play_window._notice
    assert (play_window.selection.start, play_window.selection.end) == (10000, 90000)
    QTest.keyClick(play_window, Key.Key_W)
    assert play_window.view.span == 48000 and play_window.playing


def test_loop_mode(play_window):
    window = play_window
    QTest.keyClick(window, Key.Key_L)
    window.grab()
    player = play(window)
    assert player.loop
    QTest.keyClick(window, Key.Key_L)
    assert not player.loop and not window.loop
    QTest.keyClick(window, Key.Key_Escape)
    player = play(window, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(window, Key.Key_L)
    assert window.loop and not player.loop  # Ctrl+Space plays once, whatever happens


def test_loop_on_and_off_are_always_shown_at_the_same_place(play_window, monkeypatch):
    window, drawn = play_window, []
    monkeypatch.setattr(window, "_draw_label", lambda painter, text, colour, **where:
                        drawn.append((text, where)))
    window.grab()
    QTest.keyClick(window, Key.Key_L)
    window.grab()
    QTest.keyClick(window, Key.Key_L)
    window.grab()
    assert [text for text, _ in drawn] == ["Loop off", "Loop on", "Loop off"]  # and nothing else
    assert drawn[0][1] == drawn[1][1] == drawn[2][1]


def test_the_prepared_slice_is_used_again_until_a_marker_moves(play_window):
    window = play_window
    first = play(window).sound
    QTest.keyClick(window, Key.Key_Space)
    assert play(window).sound is first
    QTest.keyClick(window, Key.Key_Space)
    QTest.keyClick(window, Key.Key_D)
    assert play(window).sound is not first and first.file.closed


def test_the_cursor_goes_back_to_start(play_window):
    window = play_window
    play(window)
    window._player.finished = True
    window._follow_playback()
    assert not window.playing and window.cursor is None
    window.cursor = 10005
    hold(window, Key.Key_D, 0.2)  # Start passes the cursor
    assert window.cursor is None


def test_a_playback_problem_is_shown_and_nothing_is_lost(play_window, capsys):
    window = play_window
    player = play(window)
    player.finished, player.error, player.detail = True, "The sound stopped", "pacat said so"
    window._follow_playback()
    assert window._notice == "The sound stopped" and not window.playing
    assert "pacat said so" in capsys.readouterr().err
    assert (window.selection.start, window.selection.end) == (10000, 90000)
    window.recording.path.unlink()
    QTest.keyClick(window, Key.Key_D)
    play(window)
    assert "doesn't exist" in window._notice and not window.playing


def test_preparing_can_be_cancelled(play_window, monkeypatch):
    window = play_window
    monkeypatch.setattr("scarve.playback.Prepared._write",
                        lambda self: self._cancelled.wait(5))
    QTest.keyClick(window, Key.Key_Space)
    window._waiting = (*window._waiting[:2], 0.0)  # asked for a long time ago
    QTest.keyClick(window, Key.Key_D)
    assert "Preparing" in window._notice
    window._clear_notice()
    window.grab()
    QTest.keyClick(window, Key.Key_Escape)
    assert not window.playing and window._prepared is None


def test_quitting_while_playing(play_window):
    player = play(play_window)
    QTest.keyClick(play_window, Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    assert player.stopped and player.sound.file.closed


# ---- saving ---------------------------------------------------------------

@pytest.fixture
def save_window(play_window):
    play_window._known_tags._thread.join()
    play_window._known_tags.add(["drums", "dusty", "dusty"])
    return play_window


def typed(window, text, field="name"):
    QTest.keyClicks(getattr(window.panel, field), text)


def key(window, which, field="name", modifiers=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(getattr(window.panel, field), which, modifiers)


def finish(window):
    window._saver.wait()
    window._follow_saving()


def saved(window):
    return sorted(path.name for path in (window.folder / "all").iterdir())


def test_name_tags_and_save(save_window):
    window = save_window
    QTest.keyClick(window, Key.Key_Return)
    assert window.panel.isVisible()
    assert window.panel.name.text() == "take-0m00s"
    assert window.panel.name.selectedText() == "take-0m00s"  # typing replaces it
    typed(window, "wasd l")  # letters are only letters here
    key(window, Key.Key_Tab)
    window.panel.tags.setFocus()  # nothing has the focus without a real desktop
    typed(window, "Drums kick", "tags")
    window.grab()
    key(window, Key.Key_Return, "tags")
    finish(window)
    assert saved(window) == ["wasd-l.flac"]
    assert (window.folder / "drums" / "wasd-l.flac").is_symlink()
    assert not window.panel.isVisible() and window._recap[1:] == [("Name", "wasd-l.flac"),
                                                                    ("Tags", "drums, kick")]
    assert window._recap[0] == ("Library", str(window.folder))
    window.grab()
    QTest.keyClick(window, Key.Key_W)  # hides it, and zooms as usual
    assert not window._recap and window.view.span == 48000
    assert (window.selection.start, window.selection.end) == (10000, 90000)
    assert window._known_tags.suggest("k", []) == ["kick"]


def test_enter_twice_saves_but_a_held_enter_does_not(save_window):
    window = save_window
    QTest.keyClick(window, Key.Key_Return)
    held = QKeyEvent(QEvent.Type.KeyPress, Key.Key_Return, Qt.KeyboardModifier.NoModifier, "", True)
    QApplication.sendEvent(window.panel.name, held)
    assert window._saver is None
    key(window, Key.Key_Enter)
    finish(window)
    assert saved(window) == ["take-0m00s.flac"]


def test_an_emptied_name_uses_the_default_one(save_window):
    QTest.keyClick(save_window, Key.Key_Return)
    save_window.panel.name.clear()
    key(save_window, Key.Key_Return)
    finish(save_window)
    assert saved(save_window) == ["take-0m00s.flac"]


def test_tags_go_in_boxes(save_window):
    window, chosen = save_window, save_window.panel.chosen
    QTest.keyClick(window, Key.Key_Return)
    assert "Used before" in window.panel._hint.text()
    typed(window, "d", "tags")
    assert window.panel._hint.text().index("dusty") < window.panel._hint.text().index("drums")
    key(window, Key.Key_Tab, "tags")  # completes with the first suggestion
    assert chosen.values == ["dusty"] and window.panel.tags.text() == ""
    typed(window, "Dr,um;", "tags")  # these can't be in a tag: ignored
    assert chosen.values == ["dusty"] and window.panel.tags.text() == "Drum"
    key(window, Key.Key_Space, "tags")  # a space takes exactly what was typed
    assert chosen.values == ["dusty", "drum"]
    typed(window, "drums", "tags")
    assert "used before" in window.panel._hint.text()
    assert "new" not in window.panel._hint.text()
    window.panel.tags.clear()
    typed(window, "new", "tags")
    key(window, Key.Key_Tab, "tags")  # Tab only completes, and there is nothing to
    assert chosen.values == ["dusty", "drum"] and window.panel.tags.text() == "new"
    key(window, Key.Key_Space, "tags")
    key(window, Key.Key_Space, "tags")
    assert chosen.values == ["dusty", "drum", "new"] and window.panel.tags.text() == ""
    typed(window, "x", "tags")
    key(window, Key.Key_Backspace, "tags")  # deletes the x
    assert len(chosen.values) == 3
    key(window, Key.Key_Backspace, "tags")  # nothing typed: the last box
    assert chosen.values == ["dusty", "drum"]
    window.panel.tags.insert("a, Dusty ; b, c")  # as when pasting
    assert chosen.values == ["dusty", "drum", "a", "b"] and window.panel.tags.text() == "c"
    window.grab()
    key(window, Key.Key_Return, "tags")
    finish(window)
    folders = sorted(path.name for path in window.folder.iterdir())
    assert folders == ["a", "all", "b", "c", "drum", "dusty"]


def test_keys_that_change_field(save_window, monkeypatch):
    panel, went = save_window.panel, []
    monkeypatch.setattr(panel.name, "setFocus", lambda: went.append("name"))
    monkeypatch.setattr(panel.tags, "setFocus", lambda: went.append("tags"))
    for field, which in (("name", Key.Key_Tab), ("tags", Key.Key_Tab), ("tags", Key.Key_Up),
                         ("name", Key.Key_Down), ("tags", Key.Key_Backtab)):
        key(save_window, which, field)
    assert went == ["tags", "name", "tags", "name"]  # Tab does nothing in the tags


def test_the_library_is_shown_from_the_home_folder(save_window, monkeypatch):
    monkeypatch.setenv("HOME", str(save_window.folder.parent))
    QTest.keyClick(save_window, Key.Key_Return)
    key(save_window, Key.Key_Return)
    finish(save_window)
    assert save_window._recap[0] == ("Library", "~/library")
    assert save_window._recap[2] == ("Tags", "none")


def test_many_tags_take_several_lines(save_window):
    window = save_window
    window.resize(420, 400)
    QTest.keyClick(window, Key.Key_Return)
    before = window.panel.height()
    window.panel.chosen.add([f"a-long-tag-{i}" for i in range(6)])
    boxes = [box.geometry() for box in window.panel.chosen._boxes]
    assert all(window.panel.chosen.rect().contains(box) for box in boxes)
    assert not any(a.intersects(b) for i, a in enumerate(boxes) for b in boxes[:i])
    assert window.panel.height() > before
    assert window.rect().contains(window.panel.geometry())


def test_enter_only_closes_the_recap(save_window):
    window = save_window
    QTest.keyClick(window, Key.Key_Return)
    key(window, Key.Key_Return)
    finish(window)
    assert window._recap
    QTest.keyClick(window, Key.Key_Return)
    assert not window._recap and not window.panel.isVisible()
    QTest.keyClick(window, Key.Key_Return)  # and then it saves again, as usual
    assert window.panel.isVisible()


def test_a_file_in_the_way_of_a_tag_folder_is_explained(save_window):
    (save_window.folder / "drums").touch()
    QTest.keyClick(save_window, Key.Key_Return)
    typed(save_window, "drums", "tags")
    key(save_window, Key.Key_Return, "tags")
    finish(save_window)
    assert "drums" in save_window._recap[-1][1] and "a file" in save_window._recap[-1][1]


def test_a_disk_without_links_is_explained(save_window, monkeypatch):
    def refuse(library, sample, tags):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr("scarve.library.link", refuse)
    QTest.keyClick(save_window, Key.Key_Return)
    key(save_window, Key.Key_Return)
    finish(save_window)
    assert "can't hold the tag folders" in save_window._recap[-1][1]
    save_window.resize(420, 260)
    save_window.grab()
    assert saved(save_window) == ["take-0m00s.flac"]


def test_escape_closes_the_panel(save_window):
    QTest.keyClick(save_window, Key.Key_Return)
    key(save_window, Key.Key_Escape)
    assert not save_window.panel.isVisible() and saved(save_window) == []
    QTest.keyClick(save_window, Key.Key_D)
    assert save_window.selection.start > 10000  # the keys work again


def test_the_window_ignores_keys_while_the_panel_is_open(save_window):
    QTest.keyClick(save_window, Key.Key_Return)
    for which in (Key.Key_Up, Key.Key_Down, Key.Key_D):
        QTest.keyClick(save_window, which)
    assert save_window.view.span == 96000 and save_window.selection.start == 10000


def test_saving_stops_the_sound(save_window):
    player = play(save_window)
    QTest.keyClick(save_window, Key.Key_Return)
    assert player.stopped and save_window.panel.isVisible() and not save_window.playing


def test_a_failed_save_keeps_what_was_typed(save_window):
    window = save_window
    QTest.keyClick(window, Key.Key_Return)
    typed(window, "kick")
    (window.folder / "all").rmdir()
    key(window, Key.Key_Return)
    finish(window)
    assert "doesn't exist any more" in window.panel._info.text()
    assert window.panel.isVisible() and window.panel.name.text() == "kick"
    (window.folder / "all").mkdir()
    key(window, Key.Key_Return)
    finish(window)
    assert saved(window) == ["kick.flac"]


def test_an_unexpected_error_keeps_what_was_typed(save_window, monkeypatch):
    def fail(self, path):
        raise ValueError("a surprise")
    monkeypatch.setattr("scarve.library.Saver._write", fail)
    window = save_window
    QTest.keyClick(window, Key.Key_Return)
    typed(window, "kick")
    key(window, Key.Key_Return)
    finish(window)
    assert window.panel.isVisible() and window.panel.name.text() == "kick"
    assert "couldn't be written" in window.panel._info.text() and not window._recap


def test_a_save_can_be_cancelled(save_window, monkeypatch):
    window = save_window
    monkeypatch.setattr("scarve.library.Saver._write", lambda self, path: self._cancelled.wait(5))
    QTest.keyClick(window, Key.Key_Return)
    typed(window, "kick")
    key(window, Key.Key_Return)
    typed(window, "more")  # nothing can be typed meanwhile
    window._follow_saving()
    assert "Saving" in window.panel._info.text()
    key(window, Key.Key_Escape)
    held = QKeyEvent(QEvent.Type.KeyPress, Key.Key_Escape, Qt.KeyboardModifier.NoModifier, "", True)
    QApplication.sendEvent(window.panel.name, held)  # Esc is still down
    assert window.panel.isVisible() and window.panel.name.text() == "kick"
    assert saved(window) == [] and window._saver is None


def test_quitting_while_saving_finishes_the_sample(save_window):
    QTest.keyClick(save_window, Key.Key_Return)
    key(save_window, Key.Key_Return)
    save_window.close()
    assert saved(save_window) == ["take-0m00s.flac"]


def test_a_save_that_fails_while_quitting_is_told_in_the_terminal(save_window, capsys):
    QTest.keyClick(save_window, Key.Key_Return)
    (save_window.folder / "all").rmdir()
    key(save_window, Key.Key_Return)
    save_window.close()
    assert "wasn't saved" in capsys.readouterr().err


def test_the_panel_fits_in_the_smallest_window(save_window):
    save_window.resize(420, 260)
    QTest.keyClick(save_window, Key.Key_Return)
    save_window.panel.ready("This folder doesn't exist any more: " + "/a/long/path" * 6)
    assert save_window.rect().contains(save_window.panel.geometry())
