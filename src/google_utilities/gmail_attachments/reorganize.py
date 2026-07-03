"""One-off migration: move attachments sitting flat in the output
directory into <output_dir>/<year>/<month>/ subfolders, matching how
`download` now organizes new files, and update the state file's
recorded paths to match so nothing is re-downloaded or loses its
cleanup history."""
from datetime import datetime
from pathlib import Path

from .downloader import MEDIA_SUFFIXES, unique_path, year_month_dir
from .state import DownloadState


def run_reorganize(output_dir: Path, state_path: Path, dry_run=False, log=print):
    output_dir = output_dir.resolve()
    state = DownloadState(state_path) if state_path.exists() else None
    known_ms = state.file_dates() if state else {}

    old_to_new = {}
    moved = 0

    for p in sorted(output_dir.iterdir()):
        if not p.is_file() or p.suffix.lower() not in MEDIA_SUFFIXES:
            continue

        ms = known_ms.get(p.name)
        dt = datetime.fromtimestamp(ms / 1000) if ms else datetime.fromtimestamp(p.stat().st_mtime)
        target_dir = year_month_dir(output_dir, dt)

        if dry_run:
            target_path = target_dir / p.name
        else:
            target_dir.mkdir(parents=True, exist_ok=True)
            target_path = unique_path(target_dir, p.name)
            p.rename(target_path)

        verb = "Would move" if dry_run else "Moved"
        log(f"{verb} {p.name} -> {target_path.relative_to(output_dir)}")
        old_to_new[str(p)] = str(target_path)
        moved += 1

    if state and not dry_run and old_to_new:
        for info in state.messages.values():
            info["saved_files"] = [old_to_new.get(f, f) for f in info.get("saved_files", [])]
        for digest, path in state.content_hashes.items():
            if path in old_to_new:
                state.content_hashes[digest] = old_to_new[path]
        state.save()
        log("State file updated with new paths.")

    verb = "Would move" if dry_run else "Moved"
    log(f"Done. {verb} {moved} file(s) into year/month folders.")
    return moved
