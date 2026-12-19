"""Manual, local-only Qt editor. File objects own drafts even off selection."""

from datetime import datetime
import os
import sqlite3
import tempfile
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel
from PySide6.QtCore import QSettings, QStandardPaths, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QImageReader, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QWidget,
)

from . import library
from .controls import STYLE, Tokens, button, completion, layout, symbol
from .storage import LIBRARY, Track, guard
from .tags import FIELDS, SUGGEST, TYPES, Art, Problem, timed_lines


def label(text, kind="muted"):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setProperty(kind, True)
    return w


def rule():
    w = QFrame()
    w.setFixedHeight(1)
    w.setStyleSheet("background:#303030;")
    return w


def menu_button(name, items, tip, icon=None):
    b = button(name, icon=icon, tip=tip)
    m = QMenu(b)
    for text, fn in items:
        m.addAction(text, fn)
    b.clicked.connect(
        lambda checked=False: m.popup(b.mapToGlobal(b.rect().bottomLeft()))
    )
    return b


class Worker(QThread):
    progress = Signal(str)

    def __init__(self, fn, parent):
        super().__init__(parent)
        self.fn = fn
        self.error = ""
        self.result = None

    def run(self):
        try:
            self.result = self.fn(self.progress.emit)
        except Exception as e:  # noqa: BLE001 - report individual track or worker failure
            self.error = str(e) or type(e).__name__


def save_batch(tracks, report):
    errors = []
    for n, t in enumerate(tracks, 1):
        report(f"Verifying {n} of {len(tracks)} • {t.path.name}")
        try:
            t.save()
        except Exception as e:  # noqa: BLE001 - report individual track or worker failure
            errors.append(f"{t.path.name} — {e}")
    return errors


class Tracks(QTreeWidget):
    def currentRow(self):
        return self.indexOfTopLevelItem(self.currentItem())

    def setCurrentRow(self, index):
        self.setCurrentItem(self.topLevelItem(index), 0,
                            QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)

    def item(self, index):
        return self.topLevelItem(index)


class Window(QMainWindow):
    def __init__(self, root=LIBRARY, cache=None, settings=None):
        super().__init__()
        self.root = Path(root)
        self.cache = (
            cache
            or Path(
                QStandardPaths.writableLocation(
                    QStandardPaths.StandardLocation.CacheLocation
                )
            )
            / "suggestions.db"
        )
        self.settings = settings or QSettings("Metadata", "Metadata")
        self.setWindowTitle("Metadata")
        self.setWindowIcon(symbol("tag"))
        self.setStyleSheet(STYLE)
        self.setMinimumSize(1040, 650)
        self.resize(1600, 800)
        self.tracks = []
        self.opened = {}
        self.batch = 0
        self.selected = []
        self.inputs = {}
        self.loading = False
        self.worker = None
        self.cover_image = QPixmap()
        self.body = QWidget()
        self.setCentralWidget(self.body)
        page = layout(self.body, True, 0)
        bar = layout(space=2)
        bar.setContentsMargins(13, 9, 18, 9)
        bar.addWidget(
            button(" Open files", self.open_files, "folder", "Open tracks (Ctrl+O)")
        )
        bar.addWidget(
            menu_button(
                "",
                [
                    ("Open folder…", self.open_folder),
                    ("Close selected tracks", self.close_selected),
                ],
                "More file actions",
                "down",
            )
        )
        bar.addSpacing(14)
        self.reload_button = button(
            " Refresh tracks",
            self.reload,
            "refresh",
            "Reread the selection from disk (F5)",
        )
        bar.addWidget(self.reload_button)
        bar.addWidget(
            menu_button(
                "",
                [
                    ("Refresh tracks    F5", self.reload),
                    ("Refresh library index", self.reindex),
                ],
                "Refresh options",
                "down",
            )
        )
        bar.addStretch()
        self.erase = button(" Remove all metadata…", self.clear_all, "erase")
        self.undo = button(" Revert", self.revert, "undo")
        self.save_button = button(
            " Save", self.save, "save", "Save selected changes (Ctrl+S)"
        )
        self.save_button.setObjectName("save")
        for w in [self.erase, self.undo, self.save_button]:
            bar.addSpacing(9)
            bar.addWidget(w)
        page.addLayout(bar)
        page.addWidget(rule())
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(2)
        self.split.setChildrenCollapsible(False)
        page.addWidget(self.split, 1)
        self.build_list()
        self.build_fields()
        self.build_right()
        self.split.setSizes([640, 550, 410])
        self.split.setStretchFactor(1, 1)
        page.addWidget(rule())
        status = layout()
        status.setContentsMargins(21, 8, 21, 8)
        self.status = label("")
        self.reference = label("")
        status.addWidget(self.status, 1)
        status.addWidget(self.reference)
        page.addLayout(status)
        self.status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        for key, fn in [
            ("Ctrl+O", self.open_files),
            ("Ctrl+Shift+O", self.open_folder),
            ("Ctrl+W", self.close_selected),
            ("F5", self.reload),
            ("Ctrl+S", self.save),
        ]:
            QShortcut(key, self, activated=fn)
        for name, restore in [
            ("window", self.restoreGeometry),
            ("horizontal", self.split.restoreState),
            ("vertical", self.vertical.restoreState),
        ]:
            if self.settings.contains(name):
                restore(self.settings.value(name))
        self.refresh_choices()
        self.selection()
        self.list.setFocus()

    def build_list(self):
        pane = QWidget()
        col = layout(pane, True, 5)
        col.setContentsMargins(12, 13, 12, 12)
        row = layout()
        self.list = Tracks()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setRootIsDecorated(False)
        self.list.setStyleSheet("""
            QTreeWidget {border:0;outline:none;background:black;}
            QTreeWidget::item {height:36px;padding:0 4px;}
            QTreeWidget::item:hover {background:#383838;}
            QTreeWidget::item:selected {background:#606060;color:white;}
            QHeaderView::section {background:#121212;color:#ddd;padding:6px;border:0;}
        """)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.itemSelectionChanged.connect(self.selection)
        row.addSpacing(10)
        row.addWidget(label("Tracks", "heading"))
        row.addStretch()
        row.addWidget(button("Select all", self.list.selectAll))
        col.addLayout(row)
        self.columns = ["Filename", "Album", "Date added", "Date modified"]
        self.list.setHeaderLabels(self.columns)
        header = self.list.header()
        header.setStretchLastSection(False)
        header.setSectionsClickable(True)
        header.setSectionsMovable(False)
        header.setSortIndicatorShown(True)
        for i, width in enumerate([170, 135, 152, 152]):
            self.list.setColumnWidth(i, width)
        self.list.headerItem().setToolTip(2, "Opened in this session")
        self.list.headerItem().setToolTip(3, "File modification time on disk")
        self.order = self.settings.value("trackOrder", "Album")
        if self.order not in self.columns:
            self.order = "Album"
        self.desc = self.settings.value("descending", False, type=bool)
        self.indicate()
        header.sectionClicked.connect(self.sort_column)
        col.addWidget(self.list, 1)
        self.list.setAccessibleName("Working tracks")
        self.list.setToolTip(
            "Ctrl or Shift to select multiple tracks. Ctrl+W closes the selection."
        )
        pane.setMinimumWidth(192)
        self.split.addWidget(pane)

    def build_fields(self):
        self.center = QScrollArea()
        self.center.setWidgetResizable(True)
        self.center.setMinimumWidth(384)
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(27, 18, 27, 19)
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(10)
        for i in range(4):
            grid.setColumnStretch(i, 1)
        names = [
            ("title",),
            ("artists",),
            ("album",),
            ("albumartist", "composer"),
            ("lyricist", "language"),
            ("genre", "mood"),
            ("date", "track", "total"),
        ]
        for r, keys in enumerate(names):
            grid.setRowStretch(r, 1)
            x = 0
            for key in keys:
                span = 4 if len(keys) == 1 else 1 if key in ["track", "total"] else 2
                title = FIELDS[key][0]
                container = QWidget()
                f = layout(container, True, 1)
                f.addStretch(1)
                f.addWidget(label(title))
                if key == "artists":
                    ctl = Tokens(title)
                    ctl.changed.connect(lambda v, k=key: self.stage(k, v))
                else:
                    ctl = QLineEdit()
                    ctl.setAccessibleName(title)
                    ctl.setMinimumHeight(39)
                    ctl.setSizePolicy(
                        QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
                    )
                    ctl.textEdited.connect(lambda v, k=key: self.stage(k, v))
                self.inputs[key] = ctl
                f.addWidget(ctl)
                f.addStretch(1)
                grid.addWidget(container, r, x, 1, span)
                x += span
        self.center.setWidget(box)
        self.split.addWidget(self.center)

    def build_right(self):
        self.vertical = QSplitter(Qt.Orientation.Vertical)
        self.vertical.setMinimumWidth(334)
        self.vertical.setHandleWidth(2)
        self.vertical.setChildrenCollapsible(False)
        cover = QWidget()
        col = layout(cover, True, 6)
        col.setContentsMargins(23, 14, 23, 15)
        h = layout()
        h.addWidget(label("Album cover", "heading"))
        h.addStretch()
        self.zoom = button("", self.expand_cover, "expand", "View full-size cover")
        h.addWidget(self.zoom)
        col.addLayout(h)
        self.photo = QLabel()
        self.photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo.setMinimumHeight(76)
        self.photo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        col.addWidget(self.photo, 1)
        self.caption = label("")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self.caption)
        controls = layout(space=10)
        controls.addStretch()
        self.replace = button("Add…", self.add_cover)
        self.remove = button("Remove", lambda: self.stage("cover", None, True))
        for b in [self.replace, self.remove]:
            b.setMinimumWidth(110)
            b.setProperty("outline", True)
            controls.addWidget(b)
        controls.addStretch()
        col.addLayout(controls)
        self.vertical.addWidget(cover)
        lyrics = QWidget()
        ly = layout(lyrics, True, 6)
        ly.setContentsMargins(22, 10, 22, 19)
        h = layout(space=2)
        h.addWidget(label("Lyrics", "heading"))
        h.addSpacing(9)
        tabs = QButtonGroup(self)
        self.tabs = {}
        for k in ["plain", "synced"]:
            b = button(k.title(), lambda key=k: self.tab(key))
            b.setProperty("tab", True)
            b.setCheckable(True)
            tabs.addButton(b)
            self.tabs[k] = b
            h.addWidget(b)
        self.active = "plain"
        self.tabs["plain"].setChecked(True)
        h.addStretch()
        h.addWidget(
            menu_button(
                "⋯",
                [
                    ("Import lyrics…", self.import_text),
                    ("Export lyrics…", self.export_text),
                    ("Clear this version", self.clear_text),
                ],
                "Lyrics options",
            )
        )
        self.expand = button("", self.expand_text, "expand", "Expand lyrics editor")
        h.addWidget(self.expand)
        ly.addLayout(h)
        self.lyrics = QPlainTextEdit()
        self.lyrics.setAccessibleName("Lyrics")
        self.lyrics.setStyleSheet("font-size:12pt;")
        self.lyrics.textChanged.connect(
            lambda: self.stage(self.active, self.lyrics.toPlainText())
        )
        self.lyrics.setMinimumHeight(70)
        self.overwrite = button("Replace lyrics for selection…", self.unlock)
        ly.addWidget(self.overwrite)
        ly.addWidget(self.lyrics, 1)
        self.vertical.addWidget(lyrics)
        self.vertical.setSizes([400, 275])
        self.vertical.splitterMoved.connect(lambda *args: self.fit_cover())
        self.split.splitterMoved.connect(lambda *args: self.fit_cover())
        self.split.splitterMoved.connect(lambda *args: self.refresh_names())
        self.split.addWidget(self.vertical)

    def run_job(self, fn, done):
        if self.worker:
            return
        self.body.setDisabled(True)
        self.status.setText("Working…")
        worker = Worker(fn, self)
        self.worker = worker
        worker.progress.connect(self.status.setText)

        def finish():
            self.body.setEnabled(True)
            self.worker = None
            self.selection()
            if worker.error:
                self.warn(worker.error)
            else:
                done(worker.result)
            worker.deleteLater()

        worker.finished.connect(finish)
        worker.start()

    def refresh_choices(self):
        try:
            n, choices = library.load(self.cache)
        except (OSError, sqlite3.Error, TypeError, KeyError):
            n, choices = 0, {k: [] for k in SUGGEST}
        for k, vals in choices.items():
            w = self.inputs[k]
            if k == "artists":
                w.choices(vals)
            else:
                popup = completion(w, vals)
                if popup:
                    popup.activated.connect(lambda text, key=k: self.stage(key, text))
        self.reference.setText(
            f"~/Music   ·   Read-only   ·   {n:,} {'file' if n == 1 else 'files'}"
            if n
            else "Read-only ~/Music   ·   Refresh ▾ to index"
        )

    def reindex(self):
        def done(result):
            self.refresh_choices()
            n, skipped = result
            self.status.setText(f"Indexed {n:,} tracks   ·   {skipped} unreadable")

        self.run_job(
            lambda notify: library.build(
                self.root, self.cache, lambda n: notify(f"Indexing {n:,} tracks…")
            ),
            done,
        )

    def warn(self, message):
        QMessageBox.warning(self, "Metadata", str(message))

    def confirm(self, text):
        b = QMessageBox.StandardButton
        return QMessageBox.question(self, "Metadata", text, b.Yes | b.No, b.No) == b.Yes

    def open_files(self):
        if self.worker:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Open tracks",
            str(Path.home() / "Downloads"),
            "Audio (*.m4a *.flac *.mp3 *.M4A *.FLAC *.MP3)",
        )
        self.add(paths)

    def open_folder(self):
        if self.worker:
            return
        name = QFileDialog.getExistingDirectory(
            self, "Open working folder", str(Path.home() / "Downloads")
        )
        if not name:
            return
        try:
            self.add(
                sorted(p for p in Path(name).iterdir() if p.suffix.lower() in TYPES)
            )
        except OSError as e:
            self.warn(e)

    def indicate(self):
        direction = Qt.SortOrder.DescendingOrder if self.desc else Qt.SortOrder.AscendingOrder
        self.list.header().setSortIndicator(self.columns.index(self.order), direction)

    def sort_column(self, index):
        mode = self.columns[index]
        self.desc = not self.desc if mode == self.order else index >= 2
        self.settings.setValue("descending", self.desc)
        self.reorder(mode)

    def reorder(self, mode, new=None):
        self.order = mode
        self.settings.setValue("trackOrder", mode)
        self.indicate()
        selected = {t.path for t in self.selected}
        row = self.list.currentRow()
        current = self.tracks[row].path if row >= 0 else None

        def key(t):
            name = t.path.name.casefold()
            if mode == "Date added":
                return self.opened[t.path]
            if mode == "Date modified":
                return t.identity[3]
            if mode == "Filename":
                return (name,)
            album = (t.value("album") or "").strip().casefold()
            artist = (t.value("albumartist") or "").strip().casefold()
            number = str(t.value("track") or "").split("/")[0]
            index = int(number) if number.isdecimal() and len(number) < 10 else float("inf")
            return (not album, album, artist, index, name)

        before = [t.path for t in self.tracks]
        self.tracks.sort(key=key, reverse=self.desc)
        if not new and before == [t.path for t in self.tracks]:
            self.selection()
            return
        if new:
            current = next(t.path for t in self.tracks if t.path in new)
            selected = {current}
        self.list.blockSignals(True)
        try:
            self.list.clearSelection()
            for i, t in enumerate(self.tracks):
                item = self.list.item(i)
                item.setData(0, Qt.ItemDataRole.AccessibleTextRole, t.path.name)
                item.setToolTip(0, str(t.path))
                if t.path == current:
                    self.list.setCurrentRow(i)
                    self.list.scrollToItem(item)
            for i, t in enumerate(self.tracks):
                if self.list.item(i).isSelected() != (t.path in selected):
                    flags = QItemSelectionModel.SelectionFlag
                    self.list.selectionModel().select(
                        self.list.model().index(i, 0),
                        flags.Rows | (flags.Select if t.path in selected else flags.Deselect),
                    )
        finally:
            self.list.blockSignals(False)
        self.refresh_names()
        self.selection()

    def add(self, paths):
        self.batch = datetime.now()
        errors = []
        seen = {t.path for t in self.tracks}
        start = len(seen)
        for path in paths:
            if Path(path).absolute() in seen:
                continue
            try:
                t = Track.load(path, self.root)
            except Exception as e:  # noqa: BLE001 - report individual track or worker failure
                errors.append(f"{Path(path).name} — {e}")
                continue
            seen.add(t.path)
            self.opened[t.path] = self.batch
            self.tracks.append(t)
            item = QTreeWidgetItem(self.list)
            item.setData(0, Qt.ItemDataRole.AccessibleTextRole, t.path.name)
            item.setToolTip(0, str(t.path))
        if len(seen) > start:
            self.reorder(self.order, {t.path for t in self.tracks[start:]})
            QTimer.singleShot(0, self.refresh_names)
        self.selection()
        if errors:
            self.warn(
                "\n".join(errors[:8])
                + (f"\n{len(errors)} files skipped" if len(errors) > 8 else "")
            )

    def close_selected(self):
        if self.worker or not self.selected:
            return
        if any(t.dirty for t in self.selected) and not self.confirm(
            "Close these tracks and discard their pending edits?"
        ):
            return
        self.list.blockSignals(True)
        for idx in sorted((i.row() for i in [self.list.indexFromItem(item) for item in self.list.selectedItems()]), reverse=True):
            self.list.takeTopLevelItem(idx)
            self.opened.pop(self.tracks.pop(idx).path)
        if self.tracks:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self.selection()

    def common(self, key):
        if not self.selected:
            return None, False
        first = self.selected[0].value(key)
        return first, any(t.value(key) != first for t in self.selected[1:])

    def selection(self):
        self.selected = [self.tracks[i.row()] for i in [self.list.indexFromItem(item) for item in self.list.selectedItems()]]
        available = bool(self.selected)
        for w in [self.center, self.vertical, self.reload_button, self.erase]:
            w.setEnabled(available)
        self.loading = True
        for key, w in self.inputs.items():
            v, mixed = self.common(key)
            if key == "artists":
                w.show_values(() if mixed else v or (), mixed)
            else:
                if key in ("lyricist", "mood") and v:
                    v = "; ".join(v)
                w.setText("" if mixed else v or "")
                w.setPlaceholderText("Mixed" if mixed else "")
        if len(self.selected) == 1:
            other = "synced" if self.active == "plain" else "plain"
            if not self.selected[0].value(self.active) and self.selected[0].value(
                other
            ):
                self.active = other
                self.tabs[other].setChecked(True)
        self.show_lyrics()
        self.show_cover()
        self.loading = False
        self.update_status()

    def update_status(self):
        n = len(self.selected)
        count = sum(t.dirty for t in self.selected)
        self.save_button.setText(f" Save {count} files" if count > 1 else " Save")
        self.save_button.setEnabled(bool(count))
        self.undo.setEnabled(bool(count))
        self.setWindowTitle(
            "Metadata •" if any(t.dirty for t in self.tracks) else "Metadata"
        )
        self.refresh_names()
        if n == 0:
            self.status.setText("Open working files to edit their tags.")
            return
        t = self.selected[0]
        changed = set().union(*(set(tr.draft) for tr in self.selected))
        msg = f"{n} selected"
        if n == 1:
            msg += "   ·   " + t.details
        if any(tr.cleared for tr in self.selected):
            msg += "   ·   Clear staged"
        if changed:
            msg += f"   ·   {len(changed)} {'field' if len(changed) == 1 else 'fields'} edited"
        if n == 1:
            missing = [
                FIELDS[k][0]
                for k in FIELDS
                if k not in ["plain", "synced"] and not t.value(k)
            ]
            if not (t.value("plain") or t.value("synced")):
                missing.append("Lyrics")
            if missing:
                msg += f"   ·   {len(missing)} missing"
            self.status.setToolTip(
                "Missing: " + ", ".join(missing) if missing else str(t.path)
            )
        else:
            self.status.setToolTip("")
        self.status.setText(msg)

    def refresh_names(self):
        for i, t in enumerate(self.tracks):
            item = self.list.item(i)
            modified = datetime.fromtimestamp(t.identity[3] / 1e9)
            for j, value in enumerate([
                ("• " if t.dirty else "") + t.path.name, t.value("album") or "",
                self.opened[t.path].strftime("%Y-%m-%d %H:%M"),
                modified.strftime("%Y-%m-%d %H:%M")
            ]):
                item.setText(j, value)
                item.setToolTip(j, value if j else str(t.path))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "photo"):
            QTimer.singleShot(0, self.fit_cover)
        if hasattr(self, "list"):
            QTimer.singleShot(0, self.refresh_names)

    def stage(self, key, value, rerender=False):
        if self.loading or self.worker:
            return
        if key in ("lyricist", "mood") and isinstance(value, str):
            value = (value,) if value else ()
        for t in self.selected:
            t.set(key, value)
        if rerender:
            self.selection()
        else:
            self.update_status()

    def clear_all(self):
        if not self.selected:
            return
        message = f"Stage removal of all descriptive tags, lyrics and pictures on {len(self.selected)} track(s)? This replaces current drafts. Revert is available until Save."
        if any(t.old_id3 for t in self.selected):
            message += " Rebuilt MP3 tags will use ID3v2.4."
        if self.confirm(message):
            for t in self.selected:
                t.clear()
            self.selection()

    def revert(self):
        if not self.confirm("Discard pending changes for the selected tracks?"):
            return
        for t in self.selected:
            t.revert()
        self.selection()

    def reload(self):
        if self.worker or not self.selected:
            return
        if any(t.dirty for t in self.selected) and not self.confirm(
            "Discard unsaved changes on the selected tracks and reload from disk?"
        ):
            return
        errors = []
        for t in self.selected:
            try:
                t.__dict__.update(Track.load(t.path, self.root).__dict__)
            except Exception as e:  # noqa: BLE001 - report individual track or worker failure
                errors.append(f"{t.path.name} — {e}")
        self.reorder(self.order)
        if errors:
            self.warn("\n".join(errors[:6]))
        else:
            self.status.setText(f"Reloaded {len(self.selected)} tracks from disk")

    def save(self):
        if self.worker:
            return
        targets = [t for t in self.selected if t.dirty]
        if not targets:
            return

        def done(errors):
            self.reorder(self.order)
            self.status.setText(
                f"{len(targets) - len(errors)} saved and verified   ·   {len(errors)} failed"
            )
            if errors:
                self.warn("\n".join(errors[:8]))

        self.run_job(lambda report: save_batch(targets, report), done)

    def show_cover(self):
        art, mixed = self.common("cover")
        self.cover_image = QPixmap()
        if art and not mixed:
            self.cover_image.loadFromData(art.data)
        self.zoom.setEnabled(not self.cover_image.isNull())
        self.remove.setEnabled(bool(art or mixed))
        self.replace.setText("Replace…" if art or mixed else "Add…")
        self.caption.clear()
        if mixed:
            self.photo.setText("Mixed")
        elif not art:
            self.photo.setText("No cover")
        elif self.cover_image.isNull():
            self.photo.setText("Unreadable cover")
        else:
            pix = self.cover_image
            self.caption.setText(
                f"{art.mime.split('/')[-1].upper()}   ·   {pix.width()} × {pix.height()}   ·   {len(art.data) / 1024:.0f} KiB"
            )
            self.fit_cover()

    def fit_cover(self):
        if not self.cover_image.isNull():
            scale = self.devicePixelRatioF()
            img = self.cover_image.scaled(
                self.photo.size() * scale,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            img.setDevicePixelRatio(scale)
            self.photo.setPixmap(img)

    def add_cover(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select cover",
            "",
            "Cover images (*.jpg *.jpeg *.png *.JPG *.JPEG *.PNG)",
        )
        if not path:
            return
        try:
            reader = QImageReader(path)
            fmt = bytes(reader.format()).decode()
            if fmt not in ("jpeg", "png") or reader.read().isNull():
                raise Problem("Choose a valid PNG or JPEG.")
            size = reader.size()
            self.stage(
                "cover",
                Art(
                    Path(path).read_bytes(), "image/" + fmt, size.width(), size.height()
                ),
                True,
            )
        except (OSError, ValueError, RuntimeError) as e:
            self.warn(e)

    def expand_cover(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Album cover")
        dialog.resize(780, 720)
        scroll = QScrollArea()
        img = QLabel()
        img.setPixmap(self.cover_image)
        img.adjustSize()
        scroll.setWidget(img)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout(dialog).addWidget(scroll)
        dialog.exec()

    def tab(self, key):
        self.active = key
        self.tabs[key].setChecked(True)
        self.show_lyrics()

    def show_lyrics(self):
        value, mixed = self.common(self.active)
        self.lyrics.blockSignals(True)
        self.lyrics.setPlainText("" if mixed else value or "")
        self.lyrics.setPlaceholderText(
            "Mixed • Each track keeps its own lyrics."
            if mixed
            else ("[mm:ss.xx] Lyrics" if self.active == "synced" else "Enter lyrics")
        )
        self.lyrics.setReadOnly(mixed)
        self.expand.setEnabled(not mixed)
        self.overwrite.setVisible(mixed)
        self.lyrics.blockSignals(False)

    def unlock(self):
        if not self.confirm(
            "Replace the selected lyric version on all selected tracks when you edit?"
        ):
            return False
        self.overwrite.hide()
        self.lyrics.setReadOnly(False)
        self.expand.setEnabled(True)
        self.lyrics.setPlaceholderText("Enter replacement lyrics")
        self.lyrics.setFocus()
        return True

    def clear_text(self):
        if self.lyrics.isReadOnly() and not self.unlock():
            return
        self.stage(self.active, "", True)

    def expand_text(self):
        dialog = QDialog(self)
        dialog.resize(760, 630)
        dialog.setWindowTitle(self.active.title() + " lyrics")
        l = layout(dialog, True, 8, 16)
        text = QPlainTextEdit(self.lyrics.toPlainText())
        l.addWidget(text)
        flags = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(flags.Ok | flags.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        l.addWidget(buttons)
        if dialog.exec() and text.toPlainText() != self.lyrics.toPlainText():
            self.lyrics.setPlainText(text.toPlainText())

    def import_text(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import lyrics", "", "Lyrics (*.txt *.lrc *.TXT *.LRC)"
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
            key = "synced" if Path(path).suffix.lower() == ".lrc" else "plain"
            if key == "synced":
                timed_lines(text)
            if any(t.value(key) for t in self.selected) and not self.confirm(
                f"Replace {key} lyrics for this selection?"
            ):
                return
            self.stage(key, text, True)
            self.tab(key)
        except (OSError, ValueError, RuntimeError) as e:
            self.warn(e)

    def export_text(self):
        if not self.lyrics.toPlainText() or self.lyrics.isReadOnly():
            return self.warn("Select a single lyrics version with text.")
        ext = ".txt" if self.active == "plain" else ".lrc"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export lyrics",
            str(self.selected[0].path.with_suffix(ext)),
            f"Lyrics (*{ext})",
        )
        if not path:
            return
        try:
            dest = guard(path, self.root)
            if dest.suffix.lower() != ext:
                raise Problem("Choose a filename ending in " + ext)
            text = self.lyrics.toPlainText()
            if self.active == "synced":
                timed_lines(text)
            with tempfile.NamedTemporaryFile(
                dir=dest.parent, delete=False, mode="w", encoding="utf8"
            ) as out:
                tmp = Path(out.name)
                out.write(text)
            try:
                guard(dest, self.root)
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
            self.status.setText(
                f"Exported {dest.name} separately. Track edits remain staged."
            )
        except (OSError, ValueError, RuntimeError) as e:
            self.warn(e)

    def closeEvent(self, event):
        if self.worker:
            event.ignore()
            return
        if any(t.dirty for t in self.tracks) and not self.confirm(
            "Discard all unsaved edits and close?"
        ):
            event.ignore()
            return
        self.settings.setValue("window", self.saveGeometry())
        self.settings.setValue("horizontal", self.split.saveState())
        self.settings.setValue("vertical", self.vertical.saveState())
        super().closeEvent(event)
