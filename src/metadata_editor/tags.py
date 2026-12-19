"""Translate native tag structures without flattening artist lists."""

import re
from dataclasses import dataclass
from pathlib import Path

from mutagen import id3
from mutagen.flac import FLAC, Picture
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm

FIELDS = {
    "title": ("Title", "TIT2", "©nam", "TITLE"),
    "artists": ("Artists", "TPE1", "©ART", "ARTIST"),
    "album": ("Album", "TALB", "©alb", "ALBUM"),
    "albumartist": ("Album artist", "TPE2", "aART", "ALBUMARTIST"),
    "composer": ("Composer", "TCOM", "©wrt", "COMPOSER"),
    "lyricist": ("Lyricist", "TEXT", "----:com.apple.iTunes:LYRICIST", "LYRICIST"),
    "language": ("Language", "TLAN", "----:com.apple.iTunes:LANGUAGE", "LANGUAGE"),
    "genre": ("Genre", "TCON", "©gen", "GENRE"),
    "mood": ("Mood", "TMOO", "----:com.apple.iTunes:MOOD", "MOOD"),
    "date": ("Date", "TDRC", "©day", "DATE"),
    "track": ("Track", "TRCK", "trkn", "TRACKNUMBER"),
    "total": ("Total tracks", "TRCK", "trkn", "TRACKTOTAL"),
    "plain": ("Plain lyrics", "USLT", "©lyr", "LYRICS"),
    "synced": ("Synced lyrics", "SYLT", "©lyr", "LYRICS"),
    "cover": ("Album cover", "APIC", "covr", "METADATA_BLOCK_PICTURE"),
}
TYPES = {".mp3": MP3, ".m4a": MP4, ".flac": FLAC}
MULTI = {"artists", "mood", "lyricist"}
SUGGEST = tuple(list(FIELDS)[:9])
TIMED = re.compile(r"^\[(\d+):([0-5]\d)(?:[.:](\d{1,3}))?\]")


class Problem(ValueError):
    pass


@dataclass(frozen=True)
class Art:
    data: bytes
    mime: str
    width: int = 0
    height: int = 0


def timed_lines(text, *, native=False):
    result = []
    for i, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        if re.match(r"^\[[a-zA-Z]+:.*\]$", raw) and not native:
            continue
        times = []
        while m := TIMED.match(raw):
            times.append(
                (60 * int(m[1]) + int(m[2])) * 1000 + int((m[3] or "").ljust(3, "0"))
            )
            raw = raw[m.end() :]
        if not times or max(times) > 4294967295:
            raise Problem(
                f"Line {i}: use [mm:ss.xx] or [mm:ss.xxx]. MP3 SYLT cannot store LRC headers or offsets. Export a .lrc file to retain them."
            )
        result.extend((raw, t) for t in times)
    if text and not result:
        raise Problem("No timestamped lines found.")
    return sorted(result, key=lambda pair: pair[1])


def to_lrc(entries):
    return "\n".join(
        f"[{t // 60000:02}:{t // 1000 % 60:02}.{t % 1000:03}]{s}" for s, t in entries
    )


def key_for(audio, k):
    if isinstance(audio, MP3) and k == "date" and legacy(audio):
        return "TYER"
    return FIELDS[k][
        1 if isinstance(audio, MP3) else 2 if isinstance(audio, MP4) else 3
    ]


def legacy(audio):
    return (
        isinstance(audio, MP3) and audio.tags is not None and audio.tags.version[1] < 4
    )


def open_audio(path):
    suffix = Path(path).suffix.lower()
    if suffix not in TYPES:
        raise Problem("Choose MP3, M4A or FLAC audio.")
    if suffix == ".mp3":
        return MP3(path, translate=False, load_v1=False)
    return TYPES[suffix](path)


def get_values(audio, k):
    t = audio.tags
    if t is None:
        return ()
    key = key_for(audio, k)
    if isinstance(audio, MP3):
        vals = t[key].text if key in t else []
    elif isinstance(audio, MP4):
        vals = t.get(key, [])
        if key.startswith("----"):
            vals = [v.decode("utf8", errors="replace") for v in vals]
    else:
        vals = t.get(key, [])
    return tuple(map(str, vals))


def pictures(a):
    if isinstance(a, FLAC):
        return a.pictures
    if a.tags is None:
        return []
    if isinstance(a, MP3):
        return a.tags.getall("APIC")
    return a.tags.get("covr", [])


def front(a):
    images = pictures(a)
    if isinstance(a, MP4):
        return images[0] if images else None
    return next(
        (p for p in images if p.type == 3),
        next((p for p in images if p.type == 0), None),
    )


def lyric_frames(t, key):
    # ID3 serialisation can reorder frames by size. Match on description/language.
    return (
        sorted(t.getall(key), key=lambda f: (f.desc != "", f.desc, f.lang)) if t else []
    )


def read_values(a):
    d = {}
    for k in list(FIELDS)[:10]:
        seq = get_values(a, k)
        d[k] = seq if k in MULTI else next(iter(seq), "")
    t = a.tags
    d.update(plain="", synced="", cover=None, track="", total="")
    if t is None:
        return d
    if isinstance(a, MP4):
        n, total = t.get("trkn", [(0, 0)])[0]
        d.update(track=str(n or ""), total=str(total or ""))
    else:
        n, _, total = next(iter(get_values(a, "track")), "").partition("/")
        if isinstance(a, FLAC):
            total = (t.get("tracktotal") or t.get("totaltracks") or [total])[0]
        d.update(track=n, total=total)
    if isinstance(a, MP3):
        uslt = lyric_frames(t, "USLT")
        if uslt:
            d["plain"] = uslt[0].text
        sylt = lyric_frames(t, "SYLT")
        if sylt and sylt[0].format == 2:
            d["synced"] = to_lrc(sylt[0].text)
    else:
        lyrics = next(iter(get_values(a, "plain")), "")
        d["synced" if any(TIMED.match(l) for l in lyrics.splitlines()) else "plain"] = (
            lyrics
        )
    img = front(a)
    if img is not None:
        if isinstance(a, MP4):
            d["cover"] = Art(
                bytes(img),
                "image/png" if img.imageformat == MP4Cover.FORMAT_PNG else "image/jpeg",
            )
        else:
            d["cover"] = Art(img.data, img.mime)
    return d


def put_cover(a, art):
    old = front(a)
    if isinstance(a, MP4):
        images = list(pictures(a))
        if images:
            images.pop(0)
        if art:
            fmt = (
                MP4Cover.FORMAT_PNG if art.mime == "image/png" else MP4Cover.FORMAT_JPEG
            )
            images.insert(0, MP4Cover(art.data, imageformat=fmt))
        if images:
            a.tags["covr"] = images
        else:
            a.tags.pop("covr", None)
    elif isinstance(a, MP3):
        if old:
            a.tags.pop(old.HashKey)
        if art:
            desc = old.desc if old else ""
            while "APIC:" + desc in a.tags:
                desc += "front"
            a.tags.add(
                id3.APIC(encoding=3, mime=art.mime, type=3, desc=desc, data=art.data)
            )
    else:
        keep = [p for p in a.pictures if p is not old]
        a.clear_pictures()
        if art:
            pic = Picture()
            pic.data, pic.type, pic.mime = art.data, 3, art.mime
            pic.width, pic.height = art.width, art.height
            a.add_picture(pic)
        for pic in keep:
            a.add_picture(pic)


def put_lyrics(a, d, changes):
    t = a.tags
    if isinstance(a, MP3):
        for name, cls in [("plain", id3.USLT), ("synced", id3.SYLT)]:
            if name not in changes:
                continue
            items = lyric_frames(t, cls.__name__)
            old = items[0] if items else None
            if old:
                if name == "synced" and (old.format != 2 or old.type != 1):
                    raise Problem("Unsupported SYLT type. Original kept.")
                t.pop(old.HashKey)
            if d[name]:
                options = {
                    "lang": old.lang if old else "und",
                    "desc": old.desc if old else "",
                    "encoding": 3,
                }
                if name == "synced":
                    t.add(
                        cls(
                            **options,
                            type=1,
                            format=2,
                            text=timed_lines(d[name], native=True),
                        )
                    )
                else:
                    t.add(cls(**options, text=d[name]))
    else:
        if d["plain"] and d["synced"]:
            raise Problem(
                "This format uses one lyrics field. Export the other version via the lyrics menu, then explicitly clear that tab before saving."
            )
        if d["synced"]:
            timed_lines(d["synced"])
        key = key_for(a, "plain")
        if len(t.get(key, [])) > 1:
            raise Problem(
                "Multiple lyrics share this field. Edit blocked to avoid losing another version."
            )
        text = d["plain"] or d["synced"]
        if text:
            t[key] = [text]
        elif key in t:
            del t[key]


def put_track(a, d):
    num, total = d["track"], d["total"]
    for v in [num, total]:
        if v and not (v.isascii() and v.isdigit() and 1 <= int(v) <= 65535):
            raise Problem("Track and total must be positive integers up to 65535.")
    if total and num and int(total) < int(num):
        raise Problem("Track number exceeds total.")
    t = a.tags
    if isinstance(a, MP4):
        if num or total:
            t["trkn"] = [(int(num or 0), int(total or 0))]
        else:
            t.pop("trkn", None)
    elif isinstance(a, MP3):
        if total and not num:
            raise Problem("MP3 needs a track number with its total.")
        t.delall("TRCK")
        if num:
            t.add(id3.TRCK(encoding=3, text=[num + ("/" + total if total else "")]))
    else:
        for key, val in [("TRACKNUMBER", num), ("TRACKTOTAL", total)]:
            if val:
                t[key] = [val]
            elif key in t:
                del t[key]
        if "totaltracks" in t:
            if total:
                t["totaltracks"] = [total]
            else:
                del t["totaltracks"]


def apply_changes(a, d, changes):
    if a.tags is None:
        a.add_tags()
    if "cover" in changes:
        put_cover(a, d["cover"])
    if changes & {"track", "total"}:
        put_track(a, d)
    if changes & {"plain", "synced"}:
        put_lyrics(a, d, changes)
    for k in changes - {"track", "total", "cover", "plain", "synced"}:
        key = key_for(a, k)
        vals = list(d[k]) if k in MULTI else ([d[k]] if d[k] else [])
        if any("\x00" in s for s in vals):
            raise Problem("NUL characters are not allowed.")
        if isinstance(a, MP3):
            if legacy(a) and (
                len(vals) > 1
                or k == "mood"
                or (k == "date" and any(len(v) != 4 for v in vals))
            ):
                raise Problem(
                    "This edit needs ID3v2.4. No implicit conversion from ID3v2.3."
                )
            a.tags.delall(key)
            if vals:
                a.tags.add(getattr(id3, key)(encoding=3, text=vals))
        elif not vals:
            if key in a.tags:
                del a.tags[key]
        elif key.startswith("----"):
            a.tags[key] = [MP4FreeForm(v.encode()) for v in vals]
        else:
            a.tags[key] = vals
