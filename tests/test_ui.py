import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_files import art, make

from metadata_editor.storage import Track, checksum
from metadata_editor.window import Window


@pytest.fixture
def editor(tmp_path):
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    root = tmp_path / "Reference"
    root.mkdir()
    w = Window(
        root,
        tmp_path / "terms.db",
        QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat),
    )
    w.errors = []
    w.warn = lambda s: w.errors.append(str(s))
    w.confirm = lambda s: True
    w.show()
    app.processEvents()
    yield w
    wait(w)
    w.close()
    app.processEvents()


def wait(w):
    for i in range(1000):
        if w.worker is None:
            break
        QTest.qWait(10)
    assert w.worker is None


def test_ui_batch(editor, tmp_path):
    w = editor
    paths = []
    for i in range(4):
        t = Track.load(make(tmp_path / f"{i}.m4a"))
        t.set("title", f"Track {i}")
        t.set("track", str(i + 1))
        t.set("plain", f"lyrics {i}")
        t.save()
        paths.append(t.path)
    w.add(paths)
    w.list.selectAll()
    assert len(w.selected) == 4 and w.lyrics.isReadOnly()
    assert w.inputs["title"].placeholderText() == "Mixed"
    QTest.keyClicks(w.inputs["album"], "Demo")
    w.stage("cover", art(), True)
    assert "4" in w.save_button.text()
    w.save_button.click()
    wait(w)
    assert not w.errors
    for i, p in enumerate(paths):
        t = Track.load(p)
        assert t.value("cover").data == art().data
        assert t.value("title") == f"Track {i}" and t.value("album") == "Demo"
        assert t.value("track") == str(i + 1) and t.value("plain") == f"lyrics {i}"
    w.list.setCurrentRow(2)
    assert len(w.selected) == 1
    w.clear_all()
    assert w.selected[0].cleared
    w.revert()
    assert not w.selected[0].cleared
    assert w.inputs["title"].text() == "Track 2"


def test_refresh(editor, tmp_path):
    w = editor
    p = make(tmp_path / "track.mp3")
    w.add([p])
    w.inputs["title"].selectAll()
    QTest.keyClicks(w.inputs["title"], "Local draft")
    other = Track.load(p)
    other.set("title", "External change")
    other.save()
    w.confirm = lambda _: False
    w.reload()
    assert w.selected[0].value("title") == "Local draft"
    w.confirm = lambda _: True
    w.reload()
    assert w.inputs["title"].text() == "External change"
    assert not w.errors


def test_library_suggestions(editor, tmp_path):
    w = editor
    p = make(tmp_path / "reference.flac")
    ref = Track.load(p)
    ref.set("artists", ("Anika", "Siri", "Kiran"))
    ref.save()
    p = p.rename(w.root / p.name)
    w.add([make(tmp_path / "working.m4a")])
    w.inputs["title"].selectAll()
    QTest.keyClicks(w.inputs["title"], "Draft")
    w.reindex()
    wait(w)
    assert w.selected[0].value("title") == "Draft"
    widget = w.inputs["artists"]
    widget.remove(0)
    e = widget.edit
    e.setFocus()
    QTest.keyClicks(e, "SG; AK; SP")
    QTest.keyClick(e, Qt.Key.Key_Return)
    assert w.selected[0].value("artists") == ("SG", "AK", "SP")
    QTest.keyClicks(e, "Sir")
    assert e.completer().currentCompletion() == "Siri"
    QTest.keyClick(e.completer().popup(), Qt.Key.Key_Down)
    QTest.keyClick(e.completer().popup(), Qt.Key.Key_Return)
    assert w.selected[0].value("artists") == ("SG", "AK", "SP", "Siri")
    QTest.qWait(10)
    assert e.text() == ""
    QTest.keyClicks(e, "Kir")
    popup = e.completer().popup()
    QTest.qWait(20)
    pos = popup.visualRect(popup.model().index(0, 0)).center()
    QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.qWait(20)
    assert e.text() == ""
    assert widget.values == ("SG", "AK", "SP", "Siri", "Kiran")
    assert not w.errors


def test_single_fields(editor, tmp_path):
    path = make(tmp_path / "test.flac")
    editor.add([path])
    for key, text in [("lyricist", "A; B"), ("mood", "Quiet")]:
        field = editor.inputs[key]
        field.selectAll()
        QTest.keyClicks(field, text)
        assert editor.selected[0].value(key) == (text,)
    editor.save()
    wait(editor)
    assert Track.load(path).value("lyricist") == ("A; B",)
    assert Track.load(path).value("mood") == ("Quiet",)


def test_failure_isolation(editor, tmp_path):
    w = editor
    paths = [make(tmp_path / f"{i}.m4a") for i in range(2)]
    w.add(paths)
    w.list.selectAll()
    w.stage("album", "Edited")
    before = checksum(paths[0])
    os.utime(paths[0], ns=(1, 1))
    w.save()
    wait(w)
    assert len(w.errors) == 1
    assert w.tracks[0].dirty and not w.tracks[1].dirty
    assert checksum(paths[0]) == before
    assert Track.load(paths[1]).value("album") == "Edited"


def test_import_and_export(editor, tmp_path, monkeypatch):
    from metadata_editor.window import QFileDialog

    w = editor
    p = make(tmp_path / "base.mp3")
    w.add([p])
    for key, ext, lyrics in [
        ("plain", ".txt", "Clair de lune\nSecond line"),
        ("synced", ".lrc", "[00:00.010]Clair de lune\n[00:00.210]Second line"),
    ]:
        source = tmp_path / ("incoming" + ext)
        source.write_text(lyrics)
        dest = tmp_path / ("out" + ext)
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, source=source: (str(source), ""),
        )
        monkeypatch.setattr(
            QFileDialog, "getSaveFileName", lambda *args, dest=dest: (str(dest), "")
        )
        w.import_text()
        assert w.active == key
        w.export_text()
        assert dest.read_text() == lyrics
    w.save()
    wait(w)
    assert not w.errors
    assert Track.load(p).value("synced") == lyrics
    w.tab("plain")
    assert w.lyrics.toPlainText().startswith("Clair de lune")


def test_selection_drafts(editor, tmp_path):
    w = editor
    paths = [make(tmp_path / f"{i}.flac") for i in range(2)]
    w.add(paths)
    w.inputs["title"].selectAll()
    QTest.keyClicks(w.inputs["title"], "New title")
    w.list.setCurrentRow(1)
    assert w.inputs["title"].text() == "Test"
    w.list.setCurrentRow(0)
    assert w.inputs["title"].text() == "New title"
    assert Track.load(paths[0]).value("title") == "Test"
    assert w.list.item(0).text(0).endswith("0.flac")


def test_mixed_format_album(editor, tmp_path):
    paths = []
    for i, ext in enumerate(("m4a", "mp3", "flac"), 1):
        path = make(tmp_path / f"{i}.{ext}")
        t = Track.load(path)
        t.set("album", "Album")
        t.set("track", str(i))
        t.set("genre", "Soundtrack")
        t.set("artists", ("June Ellis", "Eli Reed", "Mia Lane"))
        t.set("cover", art())
        if ext == "flac":
            t.set("synced", "[00:00.100]First line")
        t.save()
        paths.append(path)
    editor.add(paths)
    assert len(editor.tracks) == 3
    assert editor.inputs["genre"].text() == "Soundtrack"
    assert editor.inputs["artists"].values == ("June Ellis", "Eli Reed", "Mia Lane")
    assert not editor.cover_image.isNull()
    editor.list.setCurrentRow(2)
    assert editor.active == "synced" and editor.lyrics.toPlainText().startswith("[00:")
    editor.list.selectAll()
    editor.stage("album", "Batch")
    editor.save()
    wait(editor)
    assert not editor.errors
    assert all(Track.load(p).value("album") == "Batch" for p in paths)


def test_sort(editor, tmp_path):
    w = editor
    paths = [make(tmp_path / f"{i}.flac") for i in range(3)]
    w.add(paths[:2])
    w.add(paths[2:])
    w.stage("title", "Draft")
    w.stage("album", "A")
    w.sort_column(2)
    assert w.tracks[0].path == paths[2]
    w.list.item(1).setSelected(True)
    w.sort_column(0)
    assert [t.path for t in w.tracks] == paths
    assert {t.path for t in w.selected} == {paths[0], paths[2]}
    assert w.tracks[2].value("title") == "Draft"
    w.tracks[0].set("album", "A")
    w.tracks[0].set("track", "10")
    w.tracks[2].set("track", "2")
    w.sort_column(1)
    assert w.tracks[0].path == paths[2]
    assert w.list.item(0).toolTip(0) == str(paths[2])
    assert {t.path for t in w.selected} == {paths[0], paths[2]}

    header = w.list.header()
    for col in [3, 3, 0, 0]:
        w.list.scrollTo(w.list.model().index(0, col))
        QTest.qWait(30)
        from PySide6.QtCore import QPoint
        QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton,
                         pos=QPoint(header.sectionViewportPosition(col)+15, 10))
        assert w.order == w.columns[col]
        assert len(w.selected) == 2
    assert w.desc
    assert w.tracks[0].path == paths[2]
