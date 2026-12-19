# Metadata

A local music tag editor for Linux, built with Python and Qt 6. Edit MP3, M4A and FLAC files in one window.

![Metadata on Linux](preview.png)

## Features

- Edit a single track or update an entire album.
- Manage multiple artists, embedded covers and plain or synced lyrics.
- Enter tags and lyrics in multiple languages using Unicode.
- Get suggestions from your music library without modifying it.
- Sort tracks by filename, album, date added or date modified.

## Getting started

Install Python 3.14, [uv](https://docs.astral.sh/uv/), FFmpeg and ffprobe. Download and extract the source ZIP, then open a terminal in the project folder.

```bash
uv sync --locked --no-dev
.venv/bin/metadata-editor
```

Open working copies outside `~/Music` with **Ctrl+O**. To enable autocomplete, choose **Refresh tracks → Refresh library index**. The index reads `~/Music` locally.

**Ctrl+S** saves selected tracks and verifies the encoded audio without re-encoding it. **F5** reloads the selection. Keep backups. Saves are applied per file and cannot be undone after writing.

## Notes

- MP3 can store plain and synced lyrics together. For M4A and FLAC, use one embedded version and export the other as a separate file.
- Support for synced lyrics and multiple artists varies by player.

## Tests

```bash
uv run --locked pytest -q
```
