"""Small filesystem helpers shared across the download/reorganize/convert
pipeline. Split out to avoid a circular import between downloader.py and
video_convert.py, which both need these."""
from pathlib import Path


def year_month_dir(output_dir: Path, dt) -> Path:
    if not dt:
        return output_dir
    return output_dir / f"{dt.year:04d}" / f"{dt.month:02d}"


def unique_path(base_dir: Path, filename: str) -> Path:
    candidate = base_dir / filename
    stem, suffix = candidate.stem, candidate.suffix
    counter = 1
    while candidate.exists():
        candidate = base_dir / f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate
