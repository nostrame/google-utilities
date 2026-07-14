"""Extracts Google Photos Takeout zip(s) into a deduped, year/month-organized
folder.

Takeout splits a large export across multiple zip parts by size, not by
album -- so a photo's media file and its `<name>.supplemental-metadata.json`
sidecar (which carries the real photoTakenTime) can land in different parts.
Every zip in --zips-dir is therefore indexed together before anything is
extracted, so a sidecar in one part can resolve a photo in another.

Google also truncates long sidecar filenames, dropping characters off the
end of `<media name>.supplemental-metadata.json` to fit a length limit, so
sidecar lookup tries an exact match first, then a truncation-aware prefix
match, before falling back to the album's own metadata.json date and
finally the zip entry's own (export-time, not photo-time) timestamp.
"""
import hashlib
import json
import os
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from ..gmail_attachments.fsutil import unique_path, year_month_dir
from .state import ExportState

TAKEOUT_PHOTOS_PREFIX = "Takeout/Google Photos"
SIDECAR_SUFFIX = ".supplemental-metadata.json"
ALBUM_METADATA_NAME = "metadata.json"
# Only ever touch files actually named like a Takeout export part -- --zips-dir
# is often pointed at a general-purpose folder (e.g. ~/Downloads) that can
# accumulate unrelated zips, and --delete-zips-after must never consider one
# of those a candidate for deletion.
TAKEOUT_ZIP_GLOB = "takeout-*.zip"


def _sidecar_for(media_name: str, json_names: set) -> str:
    exact = media_name + SIDECAR_SUFFIX
    if exact in json_names:
        return exact
    short = media_name + ".json"
    if short in json_names:
        return short
    # Truncated sidecar: its name (minus ".json") is a prefix of the media
    # name, since Google always drops characters from the right when the
    # combined name is too long. Prefer the longest match if several fit.
    candidates = [
        j
        for j in json_names
        if j != ALBUM_METADATA_NAME and media_name.startswith(j[: -len(".json")])
    ]
    return max(candidates, key=len) if candidates else None


class ZipIndex:
    """Combined view of every entry across all provided zip files, keyed by
    directory then filename, so a sidecar split into a different zip part
    than its photo can still be found."""

    def __init__(self, zip_paths):
        self._zips = {p: zipfile.ZipFile(p) for p in zip_paths}
        self.dirs = defaultdict(dict)  # dirpath -> {filename: zip_path}
        for zip_path, zf in self._zips.items():
            for info in zf.infolist():
                if info.is_dir():
                    continue
                dirpath, _, filename = info.filename.rpartition("/")
                self.dirs[dirpath].setdefault(filename, zip_path)

    def read_json(self, dirpath: str, filename: str) -> dict:
        zip_path = self.dirs[dirpath][filename]
        return json.loads(self._zips[zip_path].read(f"{dirpath}/{filename}"))

    def read_bytes(self, dirpath: str, filename: str) -> bytes:
        zip_path = self.dirs[dirpath][filename]
        return self._zips[zip_path].read(f"{dirpath}/{filename}")

    def date_time(self, dirpath: str, filename: str):
        zip_path = self.dirs[dirpath][filename]
        return self._zips[zip_path].getinfo(f"{dirpath}/{filename}").date_time

    def media_entry_keys_for_zip(self, zip_path):
        """entry_key strings (as used in ExportState) for every photo/video
        that this specific zip part is the source of, i.e. this zip's
        contribution that must be confirmed saved before it's safe to
        delete that zip."""
        keys = []
        for dirpath, files in self.dirs.items():
            if not dirpath.startswith(TAKEOUT_PHOTOS_PREFIX):
                continue
            for filename, owner_zip in files.items():
                if owner_zip == zip_path and not filename.endswith(".json"):
                    keys.append(f"{dirpath}/{filename}")
        return keys

    def close_one(self, zip_path):
        """Close just this zip's file handle, e.g. before deleting it."""
        self._zips[zip_path].close()

    def close(self):
        for zf in self._zips.values():
            zf.close()


def _photo_datetime(index: ZipIndex, dirpath: str, media_name: str, json_names: set):
    """Returns (datetime, precise) -- precise is False when we fell back to
    the album date or the zip entry's own timestamp instead of the photo's
    actual photoTakenTime."""
    sidecar = _sidecar_for(media_name, json_names)
    if sidecar:
        try:
            data = index.read_json(dirpath, sidecar)
            ts = (data.get("photoTakenTime") or {}).get("timestamp") or (
                data.get("creationTime") or {}
            ).get("timestamp")
            if ts:
                return datetime.fromtimestamp(int(ts)), True
        except (json.JSONDecodeError, ValueError, KeyError):
            pass

    if ALBUM_METADATA_NAME in json_names:
        try:
            data = index.read_json(dirpath, ALBUM_METADATA_NAME)
            ts = (data.get("date") or {}).get("timestamp")
            if ts:
                return datetime.fromtimestamp(int(ts)), False
        except (json.JSONDecodeError, ValueError, KeyError):
            pass

    return datetime(*index.date_time(dirpath, media_name)[:6]), False


def _finish_confirmed_zips(
    index: ZipIndex, state: ExportState, zip_paths, delete_zips_after, dry_run, log
):
    """For each zip whose every photo/video is now confirmed present in
    state (this run or a previous one): record its name as fully processed
    (so a future run refuses to redo it -- see the has_processed_zip check
    in run_extract), and delete it if requested. A zip with any entry not
    yet confirmed is left alone and NOT marked done -- e.g. if this run was
    a dry-run, or was interrupted before finishing that zip's directories,
    or a cross-part sidecar it needs hasn't been downloaded yet."""
    for zip_path in zip_paths:
        entry_keys = index.media_entry_keys_for_zip(zip_path)
        unconfirmed = [k for k in entry_keys if not state.has_processed(k)]
        if unconfirmed:
            log(
                f"Keeping {zip_path.name}: {len(unconfirmed)} of {len(entry_keys)} "
                "photo(s)/video(s) not yet confirmed saved."
            )
            continue

        if dry_run:
            log(f"Would finish {zip_path.name} ({len(entry_keys)} photo(s)/video(s) confirmed saved).")
            continue

        state.mark_processed_zip(zip_path.name)
        if delete_zips_after:
            log(f"Deleting {zip_path.name} ({len(entry_keys)} photo(s)/video(s) confirmed saved).")
            index.close_one(zip_path)
            zip_path.unlink()
        else:
            log(f"Finished {zip_path.name} ({len(entry_keys)} photo(s)/video(s) confirmed saved).")


def audit_zips(zips_dir: Path):
    """(in-progress .crdownload files, ready takeout-*.zip files), both
    sorted by name."""
    in_progress = sorted(zips_dir.glob("*.crdownload"))
    zip_paths = sorted(zips_dir.glob(TAKEOUT_ZIP_GLOB))
    return in_progress, zip_paths


def format_audit_report(zips_dir: Path, in_progress, zip_paths) -> str:
    lines = [f"📋 Takeout zips audit — {zips_dir}", "─" * 60]

    if in_progress:
        lines.append(f"⏳ In-progress download(s): {len(in_progress)}")
        lines.extend(f"   • {p.name}" for p in in_progress)
    else:
        lines.append("⏳ In-progress downloads: none")

    if zip_paths:
        lines.append(f"📦 Ready to process: {len(zip_paths)}")
        lines.extend(f"   • {p.name}" for p in zip_paths)
        lines.append(f"▶️  Next up: {zip_paths[0].name}")
    else:
        lines.append("📭 Ready to process: none")

    lines.append("─" * 60)
    return "\n".join(lines)


def run_extract(
    zips_dir: Path,
    output_dir: Path,
    state_path: Path,
    dry_run=False,
    delete_zips_after=False,
    skip_duplicate_zips=False,
    log=print,
):
    """skip_duplicate_zips: when a zip's name was already fully processed in
    a previous run (almost always a re-download), the default is to refuse
    to process anything at all -- appropriate for a one-shot, human-watched
    `extract` run, where the message is seen immediately. Set this to True
    (as `watch` does) to instead log a warning and skip just that zip,
    processing everything else normally -- a hard stop makes no sense
    inside an unattended loop, since nothing about retrying fixes it and it
    would otherwise block every other ready zip indefinitely."""
    zips_dir = Path(zips_dir)
    in_progress, zip_paths = audit_zips(zips_dir)
    log(format_audit_report(zips_dir, in_progress, zip_paths))

    if not zip_paths:
        if in_progress:
            log("⏸️  Nothing ready yet -- waiting on the in-progress download(s) above.")
        else:
            log("⏸️  Nothing to do.")
        return 0

    output_dir.mkdir(parents=True, exist_ok=True)
    state = ExportState(state_path)

    already_done = [p for p in zip_paths if state.has_processed_zip(p.name)]
    if already_done:
        if not skip_duplicate_zips:
            log(
                f"Not starting: already fully processed {len(already_done)} of the "
                f"{len(zip_paths)} zip(s) in {zips_dir} in a previous run: "
                f"{', '.join(p.name for p in already_done)}. If these are lingering "
                "copies, remove them (they were already deleted if --delete-zips-after "
                "was used); a genuinely new export shouldn't reuse the same filename."
            )
            return 0
        log(
            f"⚠️  Skipping {len(already_done)} zip(s) already fully processed in a "
            f"previous run (likely re-downloaded): {', '.join(p.name for p in already_done)}. "
            "Remove them from the folder whenever convenient -- they're being ignored, "
            "not reprocessed."
        )
        zip_paths = [p for p in zip_paths if p not in already_done]
        if not zip_paths:
            log("⏸️  Nothing left to do once duplicates are excluded.")
            return 0

    log(f"Indexing {len(zip_paths)} zip file(s): {', '.join(p.name for p in zip_paths)}")
    index = ZipIndex(zip_paths)
    try:
        saved = skipped_processed = skipped_dupe = fallback_dates = 0

        for dirpath, files in sorted(index.dirs.items()):
            if not dirpath.startswith(TAKEOUT_PHOTOS_PREFIX):
                continue
            json_names = {f for f in files if f.endswith(".json")}
            media_names = sorted(f for f in files if not f.endswith(".json"))
            dirty = False

            for media_name in media_names:
                entry_key = f"{dirpath}/{media_name}"
                if state.has_processed(entry_key):
                    skipped_processed += 1
                    continue

                dt, precise = _photo_datetime(index, dirpath, media_name, json_names)
                if not precise:
                    fallback_dates += 1

                data = index.read_bytes(dirpath, media_name)
                digest = hashlib.sha256(data).hexdigest()
                if state.has_content(digest):
                    skipped_dupe += 1
                    state.mark_processed(entry_key)
                    dirty = True
                    continue

                target_dir = year_month_dir(output_dir, dt)
                out_path = unique_path(target_dir, media_name)
                # Record the hash/processed status even in dry-run mode (kept
                # in memory only, never persisted -- see the `not dry_run`
                # guard below) so a second copy of the same photo later in
                # this run previews as a duplicate, and so --delete-zips-after
                # can preview deletions consistently with a real run.
                state.record_content_hash(digest, str(out_path))
                state.mark_processed(entry_key)
                if dry_run:
                    log(f"Would save {out_path}")
                else:
                    target_dir.mkdir(parents=True, exist_ok=True)
                    # Write to a temp path and atomically rename into place,
                    # rather than writing out_path directly, so a concurrent
                    # reader (e.g. an S3 backup tool scanning this directory)
                    # never observes a partially-written file.
                    tmp_path = out_path.with_name(out_path.name + ".tmp")
                    tmp_path.write_bytes(data)
                    ts = dt.timestamp()
                    os.utime(tmp_path, (ts, ts))
                    os.replace(tmp_path, out_path)
                    dirty = True
                    log(f"Saved {out_path}")
                saved += 1

            if dirty and not dry_run:
                state.save()

        _finish_confirmed_zips(index, state, zip_paths, delete_zips_after, dry_run, log)
        if not dry_run:
            state.save()
    finally:
        index.close()

    verb = "Would save" if dry_run else "Saved"
    log(
        f"Done. {verb} {saved} new file(s); skipped {skipped_processed} already-processed "
        f"entry(ies), {skipped_dupe} duplicate photo(s). {fallback_dates} file(s) used an "
        "approximate date (album date or zip export time) because no photoTakenTime sidecar "
        "was found -- if a missing sidecar turns up in a later Takeout part, re-running won't "
        "fix a file that was already saved."
    )
    return saved
