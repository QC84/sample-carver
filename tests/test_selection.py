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


def test_start_stays_in_the_first_third_and_end_in_the_last():
    view = View(100000)
    view.zoom(10, around=50000)
    for position in (50000, 70000, 30000):
        view.follow(position, "start")
        assert 0.1 - 1e-9 <= view.share(position) <= 1 / 3 + 1e-9
        view.follow(position, "end")
        assert 2 / 3 - 1e-9 <= view.share(position) <= 0.9 + 1e-9


def test_a_marker_already_in_its_zone_does_not_scroll():
    view = View(100000)
    view.zoom(10, around=50000)
    view.follow(50000, "start")
    left = view.left
    view.follow(int(left + 0.2 * view.span), "start")
    assert view.left == left


@pytest.mark.parametrize("marker", ["start", "end"])
def test_near_the_ends_of_the_recording_the_marker_goes_on(marker):
    view = View(100000)
    view.zoom(10, around=50000)
    view.follow(99999, marker)
    assert view.left + view.span == 100000 and view.share(99999) > 0.99
    view.follow(0, marker)
    assert view.left == 0


def test_show_only_moves_the_view_for_a_marker_out_of_sight():
    view = View(100000)
    view.zoom(10, around=50000)
    left = view.left
    view.show(int(left + 0.95 * view.span), "start")
    assert view.left == left
    view.show(90000, "end")
    assert 0 <= view.share(90000) <= 1
