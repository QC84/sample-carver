"""The Start and End markers, and the visible part. No drawing here.

All positions are in frames (see recording.py). End is the first frame that is
*not* in the slice, so the slice's length is simply end - start.
"""

MIN_SPAN = 64           # the deepest zoom shows this many frames
# Where the selected marker may be on screen while it moves or while zooming,
# from 0 (left edge) to 1 (right edge). What matters is the sound after Start
# and before End, so that side gets at least two thirds of the window.
ALLOWED = {"start": (0.1, 1 / 3), "end": (2 / 3, 0.9)}


class Selection:
    def __init__(self, length: int) -> None:
        self.length = length
        self.selected = "start"
        self.reset()

    def reset(self) -> None:
        self.start, self.end = 0, self.length

    def switch(self) -> None:
        self.selected = "end" if self.selected == "start" else "start"

    @property
    def position(self) -> int:
        """Where the selected marker is."""
        return self.start if self.selected == "start" else self.end

    @property
    def limits(self) -> tuple[int, int]:
        """Where the selected marker may go: Start always stays left of End."""
        if self.selected == "start":
            return 0, self.end - 1
        return self.start + 1, self.length

    def move_to(self, position: int) -> None:
        low, high = self.limits
        position = max(low, min(high, position))
        if self.selected == "start":
            self.start = position
        else:
            self.end = position


class View:
    """The part of the recording shown in the window."""

    def __init__(self, length: int) -> None:
        self.length = length
        self.show_all()

    def show_all(self) -> None:
        self.left, self.span = 0.0, float(self.length)

    def _place(self, left: float) -> None:
        self.left = max(0.0, min(self.length - self.span, left))

    def zoom(self, factor: float, around: int) -> None:
        """Show `factor` times less, keeping `around` at the same place on screen."""
        share = self.share(around)
        smallest = min(MIN_SPAN, self.length)
        self.span = max(float(smallest), min(float(self.length), self.span / factor))
        self._place(around - share * self.span)

    def share(self, position: int) -> float:
        """Where a position is on screen: 0 is the left edge, 1 the right one."""
        return (position - self.left) / self.span

    def misplaced(self, position: int, marker: str) -> float:
        """How far outside its ALLOWED zone a marker is, as a share of the window."""
        low, high = ALLOWED[marker]
        return max(0.0, low - self.share(position), self.share(position) - high)

    def follow(self, position: int, marker: str, slack: float = 0.0) -> None:
        """Scroll just enough to have the marker in its zone, widened by `slack`.

        Near the ends of the recording the view can't scroll any further, so
        the marker goes on towards the edge of the window.
        """
        low, high = ALLOWED[marker]
        share = max(low - slack, min(high + slack, self.share(position)))
        self._place(position - share * self.span)

    def show(self, position: int, marker: str) -> None:
        """Go to a marker that is out of sight. Do nothing if it is visible."""
        if not 0 <= self.share(position) <= 1:
            self.follow(position, marker)
