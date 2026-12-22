"""The panel that asks for a name and tags. It only talks to its Window."""

import re

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QLineEdit, QWidget

from .library import KnownTags, typed_tags, without_separators

STYLE = """
SavePanel { background: #262b31; border: 1px solid #4a525c; border-radius: 6px; }
QLabel { color: #98a2ad; font-size: 13px; }
QLabel#title { color: #dfe4ea; font-size: 15px; font-weight: bold; }
QLabel#problem { color: #ffb347; }
QLineEdit { background: #14171b; color: #dfe4ea; border: 1px solid #4a525c;
            border-radius: 4px; padding: 5px 8px; font-size: 14px;
            selection-background-color: #3d6f91; }
QLineEdit:focus { border-color: #ffb347; }
TagField { background: #14171b; border: 1px solid #4a525c; border-radius: 4px; }
TagField[active="true"] { border-color: #ffb347; }
QLineEdit#tag { border: none; padding: 0 2px; background: transparent; }
QLabel#box { background: #2b4257; color: #cfe6f7; border: 1px solid #4d7ea3;
             border-radius: 9px; padding: 1px 8px; }
"""
KEYS = "<b>↑ ↓</b> other field &nbsp; <b>Enter</b> save &nbsp; <b>Esc</b> cancel"


class TagField(QFrame):
    """A text field where each finished tag sits in its own small box."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.values: list[str] = []
        self._boxes: list[QLabel] = []
        self.edit = QLineEdit(self)
        self.edit.setObjectName("tag")
        self.edit.textChanged.connect(self._typed)

    def clear(self) -> None:
        self.values = []
        self.edit.clear()
        self._rebuild()

    def everything(self) -> list[str]:
        """The boxes, and what is being typed if anything."""
        return list(dict.fromkeys([*self.values, *typed_tags(self.edit.text())]))

    def add(self, tags: list[str]) -> None:
        self.values = list(dict.fromkeys([*self.values, *tags]))
        self._rebuild()

    def remove_last(self) -> None:
        self.values = self.values[:-1]
        self._rebuild()

    def _typed(self, text: str) -> None:
        *finished, rest = re.split(r"\s", without_separators(text))
        if rest != text:  # a space or a comma was typed, or several tags were pasted
            self.edit.setText(rest)  # calls this again, with nothing to split
            if finished:
                self.add(typed_tags(" ".join(finished)))
        else:
            self.changed.emit()

    def _rebuild(self) -> None:
        for box in self._boxes:
            box.hide()
            box.deleteLater()
        self._boxes = []
        for tag in self.values:
            box = QLabel(tag, self, textFormat=Qt.TextFormat.PlainText)
            box.setObjectName("box")
            box.show()
            self._boxes.append(box)
        self.arrange()
        self.changed.emit()

    def arrange(self) -> None:
        """Place the boxes one after the other, on several lines if needed."""
        x, y, room = 6, 5, self.width() - 6
        for item in (*self._boxes, self.edit):
            item.ensurePolished()  # or it doesn't know its own size yet
            wide = 120 if item is self.edit else min(item.sizeHint().width(), room - 6)
            if x > 6 and x + wide > room:
                x, y = 6, y + 28
            # The text takes what is left of its line.
            item.setGeometry(x, y, room - x if item is self.edit else wide, 24)
            x += wide + 5
        self.setFixedHeight(y + 29)

    def resizeEvent(self, event) -> None:
        self.arrange()
        super().resizeEvent(event)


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
        self.name, self.chosen = QLineEdit(), TagField()
        self.tags = self.chosen.edit  # where tags are typed
        grid = QGridLayout(self)
        grid.setContentsMargins(20, 14, 20, 12)
        grid.setVerticalSpacing(8)
        grid.addWidget(self._title, 0, 0, 1, 2)
        for row, (label, field) in enumerate((("Name", self.name), ("Tags", self.chosen)), 1):
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(field, row, 1)
        for field in (self.name, self.tags):
            field.installEventFilter(self)  # eventFilter() sees its keys first
        grid.addWidget(self._hint, 3, 1)
        grid.addWidget(self._info, 4, 0, 1, 2)
        grid.setColumnStretch(1, 1)
        self.chosen.changed.connect(self._show_suggestions)
        self.hide()

    def open(self, title: str, name: str) -> None:
        self._title.setText(title)
        self.name.setText(name)
        self.chosen.clear()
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
        self.layout().activate()  # gives the tag field its width, so its lines...
        self.chosen.arrange()
        self.adjustSize()         # ...and so the height of the panel
        self.move((window.width() - self.width()) // 2,
                  max(0, (window.height() - self.height()) // 2))

    def _suggestions(self) -> list[str]:
        return self._known.suggest(self.tags.text(), self.chosen.values)

    def _show_suggestions(self) -> None:
        tags = self._suggestions()[:6]
        typing = bool(self.tags.text().strip())
        parts = []
        for i, tag in enumerate(tags):
            # Qt would read "<" in a tag as formatting.
            tag = tag.replace("&", "&amp;").replace("<", "&lt;").replace(" ", "&nbsp;")
            colour = "#ffb347" if typing and i == 0 else "#98a2ad"
            parts.append(f'<span style="background-color:#39424b; color:{colour}">'
                         f"&nbsp;{tag}&nbsp;</span>")
        if parts:
            parts.insert(0, "<b>Tab</b>" if typing else "Used before:")
        elif typing:
            known = self._known.has(self.tags.text())
            parts = ["<b>Space</b> &nbsp;" + ("tag used before" if known else "new tag")]
        self._hint.setText(" &nbsp;".join(parts) or " ")
        if self.isVisible():
            self.place()  # the tags may need one line more, or less

    def _complete(self) -> None:
        """Put the first suggestion in a box, if a tag is being typed."""
        tags = self._suggestions()[:1]
        if self.tags.text() and tags:
            self.tags.clear()
            self.chosen.add(tags)

    def eventFilter(self, field, event) -> bool:
        """True means "dealt with": the field doesn't get the key."""
        if field is self.tags and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.chosen.setProperty("active", event.type() == QEvent.Type.FocusIn)
            self.chosen.style().unpolish(self.chosen)  # makes Qt read the style again
            self.chosen.style().polish(self.chosen)
        if event.type() != QEvent.Type.KeyPress:
            return False
        key = event.key()
        if key == Qt.Key.Key_Escape:
            if not event.isAutoRepeat():  # held: stop the save, but keep the panel
                self.cancelled.emit()
        elif event.modifiers() & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_Q:
            return False  # goes on to the window, which quits
        elif self.busy:
            pass
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            # Not a repeat: the Enter that opened the panel may still be down.
            if not event.isAutoRepeat():
                self.submitted.emit(self.name.text().strip(), self.chosen.everything())
        elif key == Qt.Key.Key_Tab and field is self.tags:
            self._complete()
        elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Down):
            self.tags.setFocus()
        elif key in (Qt.Key.Key_Backtab, Qt.Key.Key_Up):
            self.name.setFocus()
        elif key == Qt.Key.Key_Backspace and field is self.tags and not field.text():
            if not event.isAutoRepeat():  # held to delete text: stop at the boxes
                self.chosen.remove_last()
        else:
            return False
        return True
