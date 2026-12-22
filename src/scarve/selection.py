"""The Start and End markers, and the visible part. No drawing here.

All positions are in frames (see recording.py). End is the first frame that is
*not* in the slice, so the slice's length is simply end - start.
"""

MIN_SPAN = 64           # the deepest zoom shows this many frames
MARGIN = 0.1            # a moving marker keeps this share of the view around it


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
