"""Manual, transactional rebuild of the field-specific suggestion cache."""

import sqlite3
from collections import Counter
from contextlib import closing

from mutagen import MutagenError

from .tags import SUGGEST, TYPES, Problem, get_values, open_audio


def build(root, db, progress=lambda n: None):
    if not root.is_dir():
        raise Problem("Reference folder unavailable. Existing index retained.")
    counts = Counter()
    n = skipped = 0

    def fail(error):
        raise error

    for folder, _, names in root.walk(on_error=fail):
        for name in names:
            path = folder / name
            if (
                path.suffix.lower() not in TYPES
                or path.is_symlink()
                or not path.is_file()
            ):
                continue
            try:
                audio = open_audio(path)
                rows = [
                    (k, v) for k in SUGGEST for v in get_values(audio, k) if v.strip()
                ]
            except (MutagenError, ValueError, OSError, IndexError, KeyError, TypeError):
                skipped += 1
                continue
            counts.update(rows)
            n += 1
            if n % 100 == 0:
                progress(n)
    if not n:
        raise Problem("No readable tracks found. Previous suggestions retained.")
    if (
        db.resolve().is_relative_to(root.resolve())
        or db.is_symlink()
        or (db.exists() and db.stat().st_nlink != 1)
    ):
        raise Problem("Unsafe cache destination.")
    db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS terms(field TEXT, value TEXT, frequency INTEGER)"
        )
        conn.execute("CREATE TABLE IF NOT EXISTS info(tracks INTEGER)")
        conn.execute("DELETE FROM terms")
        conn.execute("DELETE FROM info")
        conn.execute("INSERT INTO info VALUES (?)", (n,))
        conn.executemany(
            "INSERT INTO terms VALUES (?,?,?)",
            [(k, v, f) for (k, v), f in counts.items()],
        )
    return n, skipped


def load(db):
    values = {k: [] for k in SUGGEST}
    if not db.is_file():
        return 0, values
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        n = conn.execute("SELECT tracks FROM info").fetchone()[0]
        for k, v in conn.execute(
            "SELECT field,value FROM terms ORDER BY frequency DESC,value"
        ):
            if k in values:
                values[k].append(v)
    return n, values
