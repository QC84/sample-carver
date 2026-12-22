import pytest

from scarve.selection import MIN_SPAN, Selection, View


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
