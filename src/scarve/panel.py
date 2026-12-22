"""The panel that asks for a name and tags. It only talks to its Window."""

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QLineEdit, QWidget

from .library import KnownTags, split_tags

STYLE = """
SavePanel { background: #262b31; border: 1px solid #4a525c; border-radius: 6px; }
QLabel { color: #98a2ad; font-size: 13px; }
QLabel#title { color: #dfe4ea; font-size: 15px; font-weight: bold; }
QLabel#problem { color: #ffb347; }
QLineEdit { background: #14171b; color: #dfe4ea; border: 1px solid #4a525c;
            border-radius: 4px; padding: 5px 8px; font-size: 14px;
            selection-background-color: #3d6f91; }
QLineEdit:focus { border-color: #ffb347; }
"""
KEYS = "<b>Tab</b> other field &nbsp; <b>Enter</b> save &nbsp; <b>Esc</b> cancel"


class SavePanel(QFrame):
    submitted = Signal(str, list)  # name, tags
    cancelled = Signal()

    def __init__(self, parent: QWidget, known: KnownTags) -> None:
        super().__init__(parent)
        self._known = known
        self.busy = False  # while saving, only Esc works
        self.setStyleSheet(STYLE)
        self._title, self._info, self._hint = QLabel(), QLabel(), QLabel()
        self._title.setObjectName("title")
        self._info.setWordWrap(True)
        self._info.setTextFormat(Qt.TextFormat.PlainText)
        self.name, self.tags = QLineEdit(), QLineEdit()
        self.tags.setPlaceholderText("separated by commas")
        grid = QGridLayout(self)
        grid.setContentsMargins(20, 14, 20, 12)
        grid.setVerticalSpacing(8)
        grid.addWidget(self._title, 0, 0, 1, 2)
        for row, (label, field) in enumerate((("Name", self.name), ("Tags", self.tags)), 1):
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(field, row, 1)
            field.installEventFilter(self)  # eventFilter() sees its keys first
        grid.addWidget(self._hint, 3, 1)
        grid.addWidget(self._info, 4, 0, 1, 2)
        grid.setColumnStretch(1, 1)
        self.tags.textChanged.connect(self._show_suggestions)
        self.hide()

    def open(self, title: str, name: str) -> None:
        self._title.setText(title)
        self.name.setText(name)
        self.tags.clear()
        self.ready()
        self.show()
        self.raise_()
        self.name.setFocus()
        self.name.selectAll()  # typing replaces it

    def ready(self, problem: str = "") -> None:
        """Let the person type, after showing what went wrong if anything did."""
        self._set_busy(False)
        self._info.setObjectName("problem" if problem else "")
        self._info.setTextFormat(Qt.TextFormat.PlainText if problem else Qt.TextFormat.RichText)
        self._info.setText(problem or KEYS)
        self._show_suggestions()
        self.place()

    def saving(self, progress: float) -> None:
        self._set_busy(True)
        self._info.setText(f"Saving: {progress:.0%} (Esc to cancel)")

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.name.setReadOnly(busy)
        self.tags.setReadOnly(busy)

    def place(self) -> None:
        """In the middle of the window."""
        window = self.parentWidget()
        self.setFixedWidth(min(520, window.width() - 16))
        self.setStyleSheet(STYLE)  # the colour of _info may have changed
        self.adjustSize()
        self.move((window.width() - self.width()) // 2,
                  max(0, (window.height() - self.height()) // 2))

    def _suggestions(self) -> list[str]:
        return self._known.suggest(self.tags.text())

    def _typing_a_tag(self) -> bool:
        return bool(self.tags.text().replace(";", ",").rpartition(",")[2].strip())

    def _show_suggestions(self) -> None:
        tags = self._suggestions()[:6]
        if not tags:
            self._hint.setText(" ")
            return
        # Qt would read "<" in a tag as formatting.
        tags = [tag.replace("&", "&amp;").replace("<", "&lt;") for tag in tags]
        if self._typing_a_tag():
            tags[0] = f'<b>Tab</b> <span style="color:#ffb347">{tags[0]}</span>'
            self._hint.setText(" &nbsp; ".join(tags))
        else:
            self._hint.setText("Used before: " + ", ".join(tags))

    def _complete(self) -> bool:
        """Finish the tag being typed with the first suggestion."""
        tags = self._suggestions()
        if not (self.tags.hasFocus() and self._typing_a_tag() and tags):
            return False
        before = split_tags(self.tags.text().replace(";", ",").rpartition(",")[0])
        self.tags.setText(", ".join([*before, tags[0]]) + ", ")
        return True

    def eventFilter(self, field, event) -> bool:
        """True means "dealt with": the field doesn't get the key."""
        if event.type() != QEvent.Type.KeyPress:
            return False
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.cancelled.emit()
        elif event.modifiers() & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_Q:
            return False  # goes on to the window, which quits
        elif self.busy:
            pass
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # Not a repeat: the Enter that opened the panel may still be down.
            if not event.isAutoRepeat():
                self.submitted.emit(self.name.text().strip(), split_tags(self.tags.text()))
        elif key == Qt.Key.Key_Backtab or key == Qt.Key.Key_Tab and not self._complete():
            (self.tags if field is self.name else self.name).setFocus()
        elif key != Qt.Key.Key_Tab:
            return False
        return True
