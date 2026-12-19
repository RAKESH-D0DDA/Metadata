import os
import subprocess

import pytest
from mutagen import id3

from metadata_editor import library
from metadata_editor.storage import Problem, Track, checksum, stream_hash
from metadata_editor.tags import Art, get_values, open_audio, timed_lines


def make(p):
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.35",
            "-metadata",
            "title=Test",
            "-metadata",
            "artist=Sample",
            str(p),
        ],
        check=True,
    )
    return p


@pytest.fixture(params=["m4a", "mp3", "flac"])
def track(tmp_path, request):
    return Track.load(
        make(tmp_path / ("test." + request.param)), tmp_path / "reference"
    )


def art(color="red"):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    img = QImage(64, 64, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return Art(bytes(buf.data()), "image/png", 64, 64)


def test_full_roundtrip(track):
    t = track
    mode = t.path.stat().st_mode
    payload = stream_hash(t.path)
    data = {
        "title": "Clair de lune",
        "artists": ("SG", "AK", "SP"),
        "album": "Moon",
        "albumartist": "Example",
        "composer": "Composer",
        "mood": ("Calm", "Quiet"),
        "lyricist": ("One", "Two"),
        "track": "2",
        "total": "4",
        "genre": "Veturi",
        "date": "2026-05-18",
        "language": "fra",
        "plain": "音楽\nTwo",
        "cover": art(),
    }
    t.clear()
    for k, v in data.items():
        t.set(k, v)
    t.save()
    assert not t.dirty
    for k, v in data.items():
        if k == "cover":
            assert t.value(k).data == v.data
        else:
            assert t.value(k) == v
    assert t.path.stat().st_mode == mode
    t.set("album", "Change")
    t.set("cover", art("green"))
    t.save()
    assert t.value("artists") == data["artists"]
    assert t.value("plain") == data["plain"]
    assert t.value("cover").data == art("green").data
    assert "Change" in subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags=album", str(t.path)],
        text=True,
    )
    t.clear()
    t.save()
    assert not any(t.original.values())
    assert not open_audio(t.path).tags
    assert stream_hash(t.path) == payload


def test_lyrics(track):
    t = track
    lrc = "[00:00.250]Nuit\n[00:00.300]Test"
    t.set("synced", lrc)
    t.set("plain", "line 1")
    if t.path.suffix != ".mp3":
        with pytest.raises(Problem, match="one lyrics"):
            t.save()
        t.set("plain", "")
    t.save()
    assert t.value("synced") == lrc
    t.set("genre", "Pop")
    t.save()
    assert t.value("synced") == lrc
    if t.path.suffix == ".mp3":
        assert t.value("plain") == "line 1"


def test_outside_change(track):
    track.set("genre", "Pop")
    os.utime(track.path, ns=(1, 1))
    before = checksum(track.path)
    with pytest.raises(Problem):
        track.save()
    assert track.dirty and checksum(track.path) == before


def test_rollback(track, monkeypatch):
    before = checksum(track.path)
    track.set("title", "draft")
    monkeypatch.setattr("metadata_editor.storage.stream_hash", lambda p: str(p))
    with pytest.raises(Problem, match="audio changed"):
        track.save()
    assert checksum(track.path) == before and track.dirty
    assert not list(track.path.parent.glob(".metadata-*"))


def test_library(tmp_path):
    r = tmp_path / "Music"
    r.mkdir()
    p = make(tmp_path / "test.m4a")
    t = Track.load(p, r)
    t.set("artists", ("SG", "AK", "SP"))
    t.save()
    p = p.rename(r / p.name)
    db = tmp_path / "index.db"
    old = checksum(p)
    assert library.build(r, db) == (1, 0)
    assert set(library.load(db)[1]["artists"]) == {"AK", "SP", "SG"}
    with pytest.raises(Problem):
        library.build(tmp_path / "missing", db)
    assert library.load(db)[0] == 1
    with pytest.raises(Problem):
        Track.load(p, r)
    link = tmp_path / "link.m4a"
    link.symlink_to(p)
    with pytest.raises(Problem):
        Track.load(link, r)
    hard = tmp_path / "hard.m4a"
    hard.hardlink_to(p)
    with pytest.raises(Problem):
        Track.load(hard, r)
    assert checksum(p) == old


def test_unrelated(tmp_path):
    p = make(tmp_path / "extra.flac")
    a = open_audio(p)
    a.tags["GENRE"] = ["Veturi", "Fusion"]
    a.tags["CUSTOM"] = ["preserve"]
    a.save()
    t = Track.load(p)
    t.set("title", "changed")
    t.save()
    a = open_audio(p)
    assert get_values(a, "genre") == ("Veturi", "Fusion") and a["CUSTOM"] == [
        "preserve"
    ]
    t.clear()
    t.save()
    assert not open_audio(p).tags


def test_legacy(tmp_path):
    p = make(tmp_path / "old.mp3")
    tags = id3.ID3(p)
    tags.update_to_v23()
    tags.save(p, v2_version=3)
    t = Track.load(p)
    t.set("album", "Edit")
    t.save()
    assert t.old_id3
    t.set("artists", ("a", "b"))
    with pytest.raises(Problem):
        t.save()


def test_bad_timing():
    with pytest.raises(Problem, match="Line 2"):
        timed_lines("[00:00.00]hello\n[00:73.11]error")


def test_other_art_and_tags(track):
    from mutagen.flac import Picture
    from mutagen.mp4 import MP4Cover

    from metadata_editor.tags import pictures

    track.set("cover", art())
    track.save()
    p = track.path
    b = art("blue")
    a = open_audio(p)
    if p.suffix == ".mp3":
        a.tags.add(id3.APIC(encoding=3, type=4, desc="back", mime=b.mime, data=b.data))
        a.tags.add(id3.TXXX(encoding=3, desc="example", text=["hidden"]))
    elif p.suffix == ".flac":
        pic = Picture()
        pic.data = b.data
        pic.mime = b.mime
        pic.type = 4
        a.add_picture(pic)
        a["X-EXTRA"] = ["untouched"]
    else:
        a.tags["covr"].append(MP4Cover(b.data, imageformat=MP4Cover.FORMAT_PNG))
        a.tags["----:com.apple.iTunes:Test"] = [b"custom"]
    a.save()
    t = Track.load(p)
    t.set("cover", art("green"))
    t.save()
    assert len(pictures(open_audio(p))) == 2
    t.set("cover", None)
    t.save()
    pics = pictures(open_audio(p))
    assert (
        len(pics) == 1 and (pics[0] if p.suffix == ".m4a" else pics[0].data) == b.data
    )
    t.clear()
    t.save()
    assert not pictures(open_audio(p)) and not open_audio(p).tags


def test_clear_fields(track):
    track.set("genre", "Soundtrack")
    track.set("plain", "Plain")
    track.set("track", "3")
    track.set("total", "4")
    track.save()
    track.set("total", "")
    track.set("genre", "")
    track.set("plain", "")
    track.save()
    assert track.value("total") == track.value("genre") == track.value("plain") == ""
    assert track.value("track") == "3"


def test_bad_track(track):
    before = checksum(track.path)
    track.set("track", "5")
    track.set("total", "2")
    with pytest.raises(Problem, match="exceeds"):
        track.save()
    assert before == checksum(track.path)


def test_other_id3_lyrics(tmp_path):
    p = make(tmp_path / "test.mp3")
    a = open_audio(p)
    for lang in ["fra", "eng"]:
        a.tags.add(id3.USLT(lang=lang, text="Sample " + lang, encoding=3, desc="verse"))
    a.save()
    t = Track.load(p)
    t.set("plain", "replacement")
    t.save()
    assert len(open_audio(p).tags.getall("USLT")) == 2


def test_missing(track):
    track.set("album", "Edited")
    track.path.unlink()
    with pytest.raises(FileNotFoundError):
        track.save()
    assert not track.path.exists()
