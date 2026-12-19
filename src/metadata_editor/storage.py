"""Per-file transactions and independent encoded stream checks."""

import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from mutagen import id3
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4

from .tags import (
    FIELDS,
    MULTI,
    Problem,
    apply_changes,
    front,
    key_for,
    legacy,
    lyric_frames,
    open_audio,
    pictures,
    read_values,
    timed_lines,
    to_lrc,
)

LIBRARY = Path.home() / "Music"
GAPLESS = {"----:com.apple.iTunes:iTunSMPB", "pgap"}


def guard(path, root):
    path = Path(path).absolute()
    resolved = path.resolve()
    if any(
        resolved.is_relative_to(base.resolve()) or path.is_relative_to(base.absolute())
        for base in (LIBRARY, Path(root))
    ):
        raise Problem("Protected reference library. Use a working copy elsewhere.")
    if path.is_symlink() or resolved != path:
        raise Problem("Use a direct path without links.")
    if path.exists():
        s = path.stat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
            raise Problem("Only regular, unlinked working files can be edited.")
        if (
            s.st_uid != os.getuid()
            or not os.access(path, os.W_OK)
            or not s.st_mode & 0o222
        ):
            raise Problem("File is read-only or belongs to another user.")
    return resolved


def stamp(path):
    s = path.stat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def stream_hash(path):
    # Force the expected local demuxer. No URL input, playlists or transcoding.
    fmt = {".mp3": "mp3", ".m4a": "mov", ".flac": "flac"}[path.suffix.lower()]
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-protocol_whitelist",
        "file",
        "-f",
        fmt,
        "-i",
        str(path),
        "-map",
        "0:a",
        "-c:a",
        "copy",
        "-f",
        "streamhash",
        "-hash",
        "sha256",
        "-",
    ]
    result = subprocess.run(args, check=False, capture_output=True, timeout=180)
    if result.returncode or not result.stdout.strip():
        raise Problem(
            "Could not verify audio: " + result.stderr.decode(errors="replace")[-300:]
        )
    return result.stdout


def snapshot(a):
    out = {}
    for k, v in (a.tags or {}).items():
        if isinstance(a, MP3):
            if k.startswith("APIC:"):
                continue
            out[k] = hashlib.sha256(repr(v).encode()).digest()
        elif isinstance(a, MP4):
            if k != "covr":
                out[k] = tuple(v) if isinstance(v, list) else v
        else:
            out[k.upper()] = tuple(v)
    out["@covers"] = tuple(
        hashlib.sha256(bytes(x) if isinstance(a, MP4) else x.data).digest()
        for x in pictures(a)
    )
    if isinstance(a, MP3):
        out["@unknown"] = tuple(getattr(a.tags, "unknown_frames", ()))
    if isinstance(a, MP4):
        out["@failed"] = repr(getattr(a.tags, "_failed_atoms", {}))
    return out


def reset(a, path):
    if isinstance(a, MP3):
        if getattr(a.tags, "unknown_frames", []):
            raise Problem("Unknown ID3 frames prevent a verified clear.")
        if a.tags and any(f.desc == "iTunSMPB" for f in a.tags.getall("COMM")):
            raise Problem("Cannot clear while safely retaining MP3 gapless metadata.")
        id3.delete(path, delete_v1=True, delete_v2=True)
        return open_audio(path)
    if isinstance(a, MP4) and getattr(a.tags, "_failed_atoms", {}):
        raise Problem("Cannot verify removal of opaque MP4 atoms.")
    for key in list((a.tags or {}).keys()):
        if not (isinstance(a, MP4) and key in GAPLESS):
            del a.tags[key]
    if isinstance(a, FLAC):
        a.clear_pictures()
    return a


def verify(a, b, fields, changes, clear):
    expect = snapshot(a)
    found = snapshot(b)
    # Compare untouched keys, including freeform tags and other lyric variants.
    for k in changes:
        key = key_for(b, k)
        if isinstance(b, MP3) and k in ("plain", "synced"):
            before = lyric_frames(a.tags, key)
            after = lyric_frames(b.tags, key)
            h = (
                before[0].HashKey
                if before and not clear
                else (after[0].HashKey if after else None)
            )
            if h:
                expect.pop(h, None)
                found.pop(h, None)
                if not fields[k] and b.tags and h in b.tags:
                    raise Problem("Lyrics removal could not be verified.")
        elif k != "cover":
            expect.pop(key, None)
            found.pop(key, None)
    if isinstance(b, FLAC) and changes & {"track", "total"}:
        for k in ["TRACKNUMBER", "TRACKTOTAL", "TOTALTRACKS"]:
            expect.pop(k, None)
            found.pop(k, None)
    if clear:
        expect = {
            k: v
            for k, v in expect.items()
            if k.startswith("@") or (isinstance(a, MP4) and k in GAPLESS)
        }
        expect["@covers"] = ()
    if "cover" in changes:
        old = front(a)
        retained = (
            []
            if clear
            else [
                hashlib.sha256(bytes(x) if isinstance(a, MP4) else x.data).digest()
                for x in pictures(a)
                if x is not old
            ]
        )
        if fields["cover"]:
            retained.append(hashlib.sha256(fields["cover"].data).digest())
        if sorted(found["@covers"]) != sorted(retained):
            raise Problem("Cover verification failed.")
        del expect["@covers"], found["@covers"]
    if expect != found:
        bad = sorted(
            k for k in set(expect) | set(found) if expect.get(k) != found.get(k)
        )
        raise Problem("Unexpected tag change: " + ", ".join(bad[:6]))
    actual = read_values(b)
    if changes & {"track", "total"}:
        changes = changes | {"track", "total"}
    for k in changes:
        want = fields[k]
        got = actual[k]
        if k == "cover":
            if not want:
                continue
            want = want.data
            got = got.data if got else None
        if isinstance(b, MP3) and k in {"plain", "synced"} and not want:
            continue
        if isinstance(b, MP3) and k == "synced":
            want = to_lrc(timed_lines(want, native=True))
        if k in {"track", "total"} and want and got:
            want, got = int(want), int(got)
        if want != got:
            raise Problem(
                f"{FIELDS[k][0]} could not be represented exactly. Original retained."
            )


def preflight(path, a, clear):
    with path.open("rb") as f:
        start = f.read(10)
        f.seek(max(0, path.stat().st_size - 512), 0)
        tail = f.read()
    if isinstance(a, MP3):
        if b"APETAGEX" in tail or start.startswith(b"APETAGEX"):
            raise Problem(
                "Secondary APE tag detected. Saving is disabled for this file."
            )
        if not clear and (
            tail[-128:-125] == b"TAG" or (legacy(a) and a.tags.version[1] != 3)
        ):
            raise Problem(
                "Legacy ID3v1 or v2.2 tag. Review a disposable copy before explicitly clearing and rebuilding."
            )
    if isinstance(a, FLAC) and (start.startswith(b"ID3") or tail[-128:-125] == b"TAG"):
        raise Problem("Nonstandard FLAC with extra ID3 tags. Saving disabled.")
    if (
        clear
        and isinstance(a, FLAC)
        and any(block.code not in {0, 1, 3, 4, 6} for block in a.metadata_blocks)
    ):
        raise Problem("Extra FLAC blocks need manual review before clearing.")
    if clear and isinstance(a, MP4) and a.chapters:
        raise Problem("Chaptered audio needs manual review before clearing.")


@dataclass
class Track:
    path: Path
    root: Path
    original: dict
    identity: tuple
    duration: float
    details: str
    draft: dict = field(default_factory=dict)
    cleared: bool = False
    old_id3: bool = False

    @classmethod
    def load(cls, path, root=LIBRARY):
        path = guard(path, root)
        before = stamp(path)
        a = open_audio(path)
        values = read_values(a)
        if before != stamp(path):
            raise Problem("File changed during opening.")
        i = a.info
        details = "   ·   ".join(
            [
                path.suffix[1:].upper(),
                f"{round(i.bitrate / 1000)} kbps",
                f"{i.sample_rate / 1000:g} kHz",
            ]
        )
        return cls(path, root, values, before, i.length, details, old_id3=legacy(a))

    @property
    def dirty(self):
        return self.cleared or bool(self.draft)

    def value(self, k):
        if k in self.draft:
            return self.draft[k]
        if self.cleared:
            return () if k in MULTI else None if k == "cover" else ""
        return self.original[k]

    def set(self, k, value):
        self.draft.pop(k, None)
        if value != self.value(k):
            self.draft[k] = value

    def revert(self):
        self.draft.clear()
        self.cleared = False

    def clear(self):
        self.draft.clear()
        self.cleared = True

    def check(self):
        guard(self.path, self.root)
        if stamp(self.path) != self.identity:
            raise Problem("File changed outside Metadata. Refresh tracks to review it.")

    def save(self):
        if not self.dirty:
            return
        self.check()
        fields = {k: self.value(k) for k in FIELDS}
        changes = set(self.draft)
        path = self.path
        with tempfile.NamedTemporaryFile(
            prefix=".metadata-", suffix=path.suffix, dir=path.parent, delete=False
        ) as f:
            tmp = Path(f.name)
        try:
            shutil.copyfile(path, tmp)
            original = open_audio(path)
            preflight(path, original, self.cleared)
            working = open_audio(tmp)
            if self.cleared:
                working = reset(working, tmp)
            apply_changes(working, fields, changes)
            if isinstance(working, MP3):
                if working.tags:
                    working.tags.save(tmp, v1=0, v2_version=3 if legacy(working) else 4)
                else:
                    id3.delete(tmp)
            else:
                working.save()
            verify(original, open_audio(tmp), fields, changes, self.cleared)
            if stream_hash(path) != stream_hash(tmp):
                raise Problem("Encoded audio changed. Original retained.")
            digest = checksum(tmp)
            shutil.copystat(path, tmp)
            os.utime(tmp, None)
            with tmp.open("rb") as f:
                os.fsync(f.fileno())
            self.check()
            os.replace(tmp, path)
            try:
                if checksum(path) != digest:
                    raise Problem("File changed after replacement.")
                fresh = Track.load(path, self.root)
            except Exception as e:
                raise Problem(
                    f"File replaced but final reread failed. Inspect it before retrying. {e}"
                ) from e
            self.__dict__.update(fresh.__dict__)
        finally:
            tmp.unlink(missing_ok=True)


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").digest()
