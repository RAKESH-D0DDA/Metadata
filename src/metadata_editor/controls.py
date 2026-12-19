"""Widgets shared by single and batch editing."""

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCompleter,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

STYLE = """
QWidget {background: #000; color:#f2f2f2; font-size: 11pt;}
QLabel[muted="true"] {color:#b7b7b7;font-size:10pt;}
QLabel[heading="true"] {font-weight:600;}
QFrame {border:0;}
QSplitter::handle {background:#303030;}
QSplitter::handle:hover {background:#a0a0a0;}
QPushButton, QToolButton { padding: 7px 9px; border:1px solid transparent; border-radius:4px; }
QPushButton[outline="true"] {border-color:#464646;}
QPushButton:hover, QToolButton:hover, QMenu::item:selected {background:#505050;}
QPushButton:focus, QToolButton:focus, QListWidget:focus {border:1px solid #a0a0a0;}
QListWidget:focus {border:1px solid transparent;}
QPushButton:disabled,QToolButton:disabled {color:#888;}
QPushButton#save {background:#eee;color:black;font-weight:600;padding:8px 18px;}
QPushButton#save:disabled {background:#393939;color:#aaa;}
QPushButton#save:hover {background:#fff;}
QPushButton#save:pressed {background:#aaa;}
QLineEdit, QTextEdit, QPlainTextEdit {border:none; border-bottom:1px solid #404040; padding:6px 0;selection-color:white;selection-background-color:#606060;}
QLineEdit:focus,QPlainTextEdit:focus {border-bottom:2px solid #a0a0a0;}
QListWidget {outline:none;border:1px solid transparent;}
QListWidget::item {height:41px; padding-left:9px; padding-right:7px;border-radius:3px;}
QListWidget::item:hover {background:#505050;}
QListWidget::item:selected, QListWidget::item:selected:!active {background:#606060;color:white;}
QMenu,QListView[popup="true"] {border:1px solid #505050; background:#090909;selection-background-color:#606060;selection-color:white;}
QMenu::item,QListView[popup="true"]::item {padding:7px 12px;}
QScrollBar:vertical {width:7px;background:black;}
QScrollBar:horizontal {height:6px;background:black;}
QScrollBar::handle {background:#505050;border-radius:3px;min-height:19px;min-width:19px;}
QScrollBar::add-line,QScrollBar::sub-line {height:0;width:0;}
QPushButton[tab="true"] {color:#bbb;border-radius:0;padding:5px 10px;}
QPushButton[tab="true"]:checked {border-bottom:2px solid #eee;color:#fff;}
QPushButton[chip="true"] {background:#181818;border-color:#393939;padding:4px 8px;font-size:10pt;}
QPushButton[chip="true"]:hover {background:#505050;}
QToolTip {color:#fff;background:#222;border:1px solid #505050;}
"""


def symbol(name):
    canvas = QPixmap(48, 48)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.scale(2, 2)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(
        QPen(
            QColor("#111" if name == "save" else "#ddd"),
            1.6,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    paths = {
        "folder": [
            [2, 20, 2, 4, 9, 4, 12, 7, 21, 7, 21, 10],
            [2, 20, 6, 10, 23, 10, 20, 20, 2, 20],
        ],
        "tag": [[3, 3, 12, 3, 22, 13, 13, 22, 3, 12, 3, 3]],
        "save": [
            [3, 3, 17, 3, 21, 7, 21, 21, 3, 21, 3, 3],
            [8, 3, 8, 9, 16, 9, 16, 3],
            [7, 21, 7, 14, 17, 14, 17, 21],
        ],
        "refresh": [[21, 2, 21, 9, 14, 9], [3, 22, 3, 15, 10, 15]],
        "erase": [
            [7, 20, 2, 15, 14, 3, 22, 11, 13, 20, 7, 20, 22, 20],
            [7, 10, 15, 18],
        ],
        "undo": [[8, 3, 2, 9, 8, 15], [2, 9, 15, 9], [15, 20, 9, 20]],
        "expand": [
            [13, 3, 21, 3, 21, 11],
            [21, 3, 14, 10],
            [3, 13, 3, 21, 11, 21],
            [3, 21, 10, 14],
        ],
        "down": [[6, 9, 12, 15, 18, 9]],
    }
    for seq in paths[name]:
        for i in range(0, len(seq) - 2, 2):
            p.drawLine(*seq[i : i + 4])
    if name == "tag":
        p.drawEllipse(7, 7, 2, 2)
    if name == "refresh":
        for start in [24, 204]:
            p.drawArc(3, 3, 18, 18, start * 16, 139 * 16)
    if name == "undo":
        p.drawArc(10, 9, 11, 11, 90 * 16, -180 * 16)
    p.end()
    return QIcon(canvas)


def layout(parent=None, vertical=False, space=6, margin=0):
    l = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    l.setSpacing(space)
    l.setContentsMargins(margin, margin, margin, margin)
    return l


def button(name, callback=None, icon=None, tip=""):
    w = QPushButton(name)
    if icon:
        w.setIcon(symbol(icon))
    if tip:
        w.setToolTip(tip)
        w.setAccessibleName(tip)
    if callback:
        w.clicked.connect(lambda checked=False: callback())
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    return w


def completion(edit, values):
    old = edit.completer()
    if old:
        old.deleteLater()
    if not values:
        edit.setCompleter(None)
        return
    c = QCompleter(values, edit)
    c.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    c.setFilterMode(Qt.MatchFlag.MatchContains)
    c.setMaxVisibleItems(8)
    c.popup().setProperty("popup", True)
    c.popup().setStyleSheet(STYLE)
    c.popup().setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    edit.setCompleter(c)
    return c


class Tokens(QWidget):
    changed = Signal(tuple)

    def __init__(self, label):
        super().__init__()
        self.values = ()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(46)
        self.strip = QWidget()
        self.row = layout(self.strip, space=5)
        self.edit = QLineEdit()
        self.edit.setMinimumWidth(52)
        self.edit.setAccessibleName(label)
        self.edit.setToolTip("Enter or ; confirms an entry. Click a name to remove it.")
        self.row.addWidget(self.edit, 1)
        self.scroll.setWidget(self.strip)
        layout(self, space=0).addWidget(self.scroll)
        self.setFocusProxy(self.edit)
        self.edit.textEdited.connect(self.typed)
        self.edit.returnPressed.connect(self.accept)

    def choices(self, values):
        c = completion(self.edit, values)
        if c:
            c.activated.connect(self.pick)

    def pick(self, name):
        self.accept(name)
        # Qt may insert the completion again after our activation handler.
        def clear_echo():
            if name in self.values and self.edit.text() == name and not self.edit.isModified():
                self.edit.clear()

        QTimer.singleShot(0, self.edit, clear_echo)

    def show_values(self, values, mixed=False):
        self.values = tuple(values)
        self.edit.clear()
        self.edit.setPlaceholderText("Mixed" if mixed else "")
        while self.row.count() > 1:
            chip = self.row.takeAt(0).widget()
            chip.hide()
            chip.deleteLater()
        for i, s in enumerate(self.values):
            chip = button(
                s.replace("&", "&&") + "  ×",
                lambda i=i: self.remove(i),
                tip="Remove " + s,
            )
            chip.setProperty("chip", True)
            chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.row.insertWidget(i, chip)
        self.row.activate()

    def remove(self, i):
        self.show_values(self.values[:i] + self.values[i + 1 :] + self.partial())
        self.changed.emit(self.values)

    def partial(self):
        t = self.edit.text().strip()
        return (t,) if t else ()

    def accept(self, name=None):
        text = (self.edit.text() if name is None else name).strip()
        if text:
            self.show_values(
                self.values if text in self.values else self.values + (text,)
            )
            self.changed.emit(self.values)
            self.scroll.ensureWidgetVisible(self.edit)

    def typed(self, text):
        if ";" in text:
            *parts, last = text.split(";")
            self.show_values(self.values + tuple(x.strip() for x in parts if x.strip()))
            self.edit.setText(last.lstrip())
            self.scroll.ensureWidgetVisible(self.edit)
        self.changed.emit(self.values + self.partial())
