import numpy as np
import pytest

from scarve.recording import Recording
from scarve.selection import MIN_SPAN, Selection, View, quiet_offset, snap


def test_start_stays_left_of_end():
    selection = Selection(1000)
    selection.move_to(5000)
    assert (selection.start, selection.end) == (999, 1000)
    selection.move_to(400)
    selection.switch()
    selection.move_to(100)
    assert (selection.start, selection.end) == (400, 401)
    selection.move_to(9999)
    assert selection.end == 1000


def test_zoom_keeps_the_marker_in_place():
    view = View(100000)
    view.zoom(4, around=30000)
    assert view.span == 25000
    assert (30000 - view.left) / view.span == pytest.approx(0.3)
    view.zoom(1 / 4, around=30000)
    assert (view.left, view.span) == (0, 100000)


def test_zoom_has_limits():
    view = View(100000)
    for _ in range(50):
        view.zoom(2, around=100000)
    assert view.span == MIN_SPAN
    assert view.left + view.span == 100000
    for _ in range(50):
        view.zoom(0.5, around=0)
    assert (view.left, view.span) == (0, 100000)


def test_view_follows_a_moving_marker():
    view = View(100000)
    view.zoom(100, around=50000)
    for position in (60000, 20000, 0, 100000):
        view.follow(position)
        assert view.left <= position <= view.left + view.span
        assert 0 <= view.left <= 100000 - view.span


def test_quiet_offset_looks_at_both_channels():
    # Left is at zero at row 1, right at row 2; both are nearly there at row 4.
    samples = np.array([[.5, .5], [0, .6], [.6, 0], [.4, .4], [.004, -.004], [.3, .3], [0, 0]])
    assert quiet_offset(samples) == 4


@pytest.fixture
def recording(make_file):
    recording = Recording(make_file())
    recording.scan()
    return recording


@pytest.mark.parametrize("direction", [1, -1])
def test_snap_finds_a_quieter_place_in_the_right_direction(recording, direction):
    for position in range(20000, 21000, 37):
        found = snap(recording, position, direction, (0, recording.length))
        assert 0 <= (found - position) * direction <= 480
        level = np.abs(recording.samples(found, found + 1)).max()
        # The two waves are never at zero together: about 0.1 is their best.
        assert level < 0.115


def test_snap_never_crosses_the_other_marker(recording):
    assert snap(recording, 20000, 1, (0, 20003)) <= 20003
    assert snap(recording, 20000, -1, (19998, 90000)) >= 19998
    assert snap(recording, 20003, 1, (0, 20003)) == 20003


def test_snap_leaves_the_ends_of_the_file_alone(recording):
    assert snap(recording, 0, -1, (0, 500)) == 0
    assert snap(recording, recording.length, 1, (10, recording.length)) == recording.length


def test_snap_in_silence_does_not_move(make_file):
    recording = Recording(make_file(data=np.zeros((5000, 2))))
    recording.scan()
    assert snap(recording, 1000, 1, (0, 5000)) == 1000
    assert snap(recording, 1000, -1, (0, 5000)) == 1000
