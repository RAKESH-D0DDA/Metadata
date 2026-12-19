# Metadata

A local music tag editor for Linux built with Qt 6 and Python. Edit MP3, M4A and FLAC files in one window with album artwork, lyrics and batch editing.

![Metadata showing sample tracks and embedded artwork](preview.png)

## Features

- Sort by filename, album, time opened or file modification time.
- Edit multiple artists individually and reuse names from a read-only index of `~/Music`.
- Change shared album information while keeping individual titles and track numbers.
- Edit plain lyrics and line-timed LRC text. Preview and replace embedded cover art.
- Verify encoded audio with FFmpeg before replacing each file. No audio re-encoding.

## Run on Linux

Developed for Fedora KDE. Use Python 3.14, [uv](https://docs.astral.sh/uv/), FFmpeg and ffprobe. The first run downloads the locked dependencies into a local virtual environment. Other Linux distributions have not been verified.

Download the source ZIP and extract it, or clone the repository.

```bash
git clone https://github.com/RAKESH-D0DDA/Metadata.git
cd Metadata
uv sync --locked --no-dev
.venv/bin/metadata-editor
```

For a ZIP download, start in the extracted directory and run the last two commands. Open working copies outside `~/Music`. The editor reserves that directory for read-only suggestions.

## Optional desktop launcher

From the project directory, register the application for your user account. Keep the project directory in place. The launcher assumes a standard Linux home path without special characters.

```bash
mkdir -p ~/.local/share/applications
sed "s|^Exec=metadata-editor |Exec=\\\"$PWD/.venv/bin/metadata-editor\\\" |" metadata-editor.desktop > ~/.local/share/applications/metadata-editor.desktop
```

Remove the launcher by deleting `~/.local/share/applications/metadata-editor.desktop`.

## Try the examples

The bundled audio consists of synthetic tones with fictional tags and sample artwork. To experiment on temporary copies, run these commands from the project directory.

```bash
trial="$(mktemp -d)" && cp examples/* "$trial/" && \
    .venv/bin/metadata-editor "$trial"/*.m4a "$trial"/*.mp3 "$trial"/*.flac
```

## Five-minute acceptance check

1. Confirm that the first file shows three individual artists, the embedded cover, Telugu lyrics and track 1 of 3. Edit a name, switch tracks and return. The draft and its pending-change dot should remain. Revert discards that draft.
2. Select all three. Change only Album. Save should count three files. After successful verification use F5 to reread. Titles, cover art, artist lists and distinct track numbers must remain intact.
3. The MP3 example has both Plain and Synced lyrics. The FLAC example has line timestamps. Use the lyrics menu to import or export UTF-8 .txt and .lrc files. Check an actual playback device before settling on a timed-lyrics workflow.
4. On one disposable file, choose Remove all metadata, confirm and inspect. Revert before saving to restore the previous values. To rebuild from scratch, stage removal again, enter replacement fields and save once. After a successful save there is no built-in rollback.
5. Optional: use the arrow beside Refresh tracks to select Refresh library index. This reads supported files under ~/Music and writes a disposable SQLite index under the user cache directory. Suggestions are field-specific. Changes to the audio files in ~/Music require a manual refresh of the index. No external service is used.

## Controls

- Ctrl+O opens files. Ctrl+Shift+O opens tracks in one folder. Ctrl+W closes selected entries without deleting them. Ctrl or Shift selects multiple tracks.
- Ctrl+S saves only selected changed files. Saving rereads them from disk. F5 refreshes selected working files and offers to discard unsaved edits. Use the separate index refresh for autocomplete. File paths appear in tooltips.
- Enter or a semicolon commits an artist. Lyricist and Mood each accept one value with suggestions. Clicking a name removes it. Genre is a single editable value with suggestions. Existing extra values survive edits to unrelated fields. Artist order follows entry order. A comma or slash remains literal. Enter ISO language codes such as tel or eng for portability. Dates use YYYY, YYYY-MM or YYYY-MM-DD for new tags.
- Mixed values stay intact unless you edit the corresponding field. Mixed lyrics require explicit replacement. Hover the bottom status for missing fields on a single file. Incomplete saves are allowed.
- Click the diagonal arrows to expand artwork or lyrics. Use the lyrics menu for file operations. Ctrl+Z in a text control undoes typing within that control. Use Revert to discard the selected drafts. There is no global history of token removals, artwork replacements or saved changes.

## Safety and known limitations

- Opening a working file requires an owned, writable regular file outside ~/Music. The application rejects symlinks, indirect paths and hard-linked working files. This check is an application guard, not an OS sandbox. Avoid bind mounts, concurrently edited or untrusted files.
- Each save stages a same-directory copy, compares readable tag representations and encoded audio stream hashes using FFmpeg stream copy, then uses atomic replacement and reopens the saved path. Disk space for a copy is required. Filesystem timestamps and inode identity change. Batch transactions are per file. A successful file stays saved if another fails. A failure after replacement is explicitly marked. Backups remain necessary.
- Clear removes supported descriptive tags and pictures. Playback data such as gapless MP4 fields can remain. Unknown blocks, secondary tags, opaque metadata or chapters may block saving or clearing. There is no guarantee of removing unrecognized metadata in arbitrary containers.
- MP3 uses ID3v2.4 for fresh tags. Simple changes to ID3v2.3 preserve the version. Some legacy edits are blocked. Ordinary MP3 reads focus on ID3v2. Plain USLT and line-timed millisecond SYLT can coexist. The editor exposes one supported variant per type. SYLT cannot store LRC header lines or offsets as entered, so remove those explicitly on a copy or use external LRC instead.
- M4A and FLAC use one embedded lyrics field in this build. Timestamped LRC text can go there. To keep plain lyrics embedded and synced lyrics separately, export the Synced draft to a matching .lrc and clear that draft before saving. Exporting alone never rewrites the audio. Some players will display timestamps literally. No playback or automatic synchronization is included.
- Cross-player multi-artist recognition, synced playback and live Fedora KDE/Wayland desktop integration need testing on actual devices. Indexing is manual and does a full rebuild. Existing artist strings with literal delimiters are preserved.

## Tests

Use `uv run --locked pytest -q` from this directory. Tests use temporary generated fixtures and copies of the included examples. No test reads or edits your collection. Qt tests run offscreen. Audio tests use local FFmpeg and ffprobe. The optional environment variable QT_SCALE_FACTOR=1.25 exercises fractional scaling.

## Layout

The Python package lives under src/metadata_editor. tags.py provides the format adapters, storage.py validates and replaces files, library.py maintains the read-only source index, controls.py implements Qt styling and artist entries and window.py coordinates editing and drafts. pyproject.toml and uv.lock define the project environment.

Click Filename, Album, Date added or Date modified to sort. Click again to reverse. Date added records opening time in the current session. Date modified comes from the file. Drag the dividers to resize the columns or widen the track pane.
