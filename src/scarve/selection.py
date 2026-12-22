"""The Start and End markers, the visible part, and snapping. No drawing here.

All positions are in frames (see recording.py). End is the first frame that is
*not* in the slice, so the slice's length is simply end - start.
"""

import numpy as np

MIN_SPAN = 64           # the deepest zoom shows this many frames
MARGIN = 0.1            # a moving marker keeps this share of the view around it
SNAP_SECONDS = 0.010    # how far snapping may look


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
        share = (around - self.left) / self.span
        smallest = min(MIN_SPAN, self.length)
        self.span = max(float(smallest), min(float(self.length), self.span / factor))
        self._place(around - share * self.span)

    def follow(self, position: int) -> None:
        """Scroll just enough to keep a moving marker away from the edges."""
        margin = MARGIN * self.span
        if position < self.left + margin:
            self._place(position - margin)
        elif position > self.left + self.span - margin:
            self._place(position + margin - self.span)

    def show(self, position: int) -> None:
        """If a marker is out of sight, put it in the middle."""
        if not self.left <= position <= self.left + self.span:
            self._place(position - self.span / 2)


def quiet_offset(samples: np.ndarray) -> int:
    """How far to go to reach a good place to cut: 0 is the first row.

    A cut clicks when the sound jumps from or to zero, so the best place is
    where the sound is at zero. Left and right are rarely at zero at the same
    instant, so this looks at the louder of the two. It takes the first place
    that is nearly as good as the best one, to stay close to the marker.
    """
    loudest = np.abs(samples).max(axis=1)
    good_enough = loudest.min() + 0.02 * loudest.max()
    return int(np.argmax(loudest <= good_enough))  # argmax: the first True


def snap(recording, position: int, direction: int, limits: tuple[int, int]) -> int:
    """The nearby place to cut, looking only in the direction of the movement.

    Otherwise a short tap could be undone by snapping back.
    """
    low, high = limits
    if position <= low or position >= high:
        return position  # already against an end of the file or the other marker
    reach = int(SNAP_SECONDS * recording.rate)
    if direction > 0:
        return position + quiet_offset(
            recording.samples(position, min(high, position + reach) + 1))
    before = recording.samples(max(low, position - reach), position + 1)
    return position - quiet_offset(before[::-1])
