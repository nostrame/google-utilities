"""Downloads Google Takeout zip parts from a list of download URLs (one per
line, e.g. scraped from the Takeout manage page), using a browser-exported
cookies.txt for authentication.

Takeout requires a signed-in session and, if the cookies are missing or
expired, silently serves an HTML sign-in page with a 200 status instead of
an error -- so every response is checked to actually start with a zip's
magic bytes before being kept, and the whole batch stops immediately on the
first response that isn't a zip rather than saving hundreds of broken
files.

The actual fetch is delegated to curl (present on macOS by default) for its
battle-tested retry handling on large files; this module just orchestrates
the list of URLs, tracks which ones have already completed (so re-running
after a stop is a plain resume), and validates each result.
"""
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

MIN_FREE_BYTES = 2 * 1024**3  # stop rather than run the disk dry
STATE_FILENAME = ".google_photos_takeout_download_state.json"


class DownloadState:
    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text()) if path.exists() else {}
        self.completed = data.get("completed", {})  # str(i) -> filename

    def is_done(self, i: int, output_dir: Path) -> bool:
        filename = self.completed.get(str(i))
        return bool(filename) and (output_dir / filename).exists()

    def mark_done(self, i: int, filename: str) -> None:
        self.completed[str(i)] = filename

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"completed": self.completed}, indent=2))


def index_of(url: str) -> int:
    return int(parse_qs(urlparse(url).query)["i"][0])


def _looks_like_zip(path: Path) -> bool:
    with path.open("rb") as f:
        return f.read(2) == b"PK"


def _filename_from_headers(headers_path: Path):
    text = headers_path.read_text(errors="ignore")
    # -L can dump headers for every redirect hop into this file; the real
    # answer is whichever Content-Disposition appears last.
    matches = re.findall(
        r'(?i)^content-disposition:.*?filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?',
        text,
        re.MULTILINE,
    )
    return unquote(matches[-1]) if matches else None


def read_urls_file(urls_file: Path):
    return [u.strip() for u in Path(urls_file).read_text().splitlines() if u.strip()]


def all_downloaded(urls, output_dir: Path) -> bool:
    """Whether every url already has a verified zip sitting in output_dir --
    i.e. a previous run_download call ran to completion for this set."""
    output_dir = Path(output_dir)
    state = DownloadState(output_dir / STATE_FILENAME)
    return all(state.is_done(index_of(u), output_dir) for u in urls)


def run_download(urls, cookies_file: Path, output_dir: Path, delay=1.0, dry_run=False, log=print):
    """urls: a list of download URLs (e.g. from read_urls_file)."""
    if not urls:
        log("No URLs to download.")
        return 0

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    state = DownloadState(output_dir / STATE_FILENAME)

    downloaded = skipped = 0
    for url in urls:
        i = index_of(url)
        if state.is_done(i, output_dir):
            skipped += 1
            continue

        free = shutil.disk_usage(output_dir).free
        if free < MIN_FREE_BYTES:
            log(
                f"Stopping: only {free / 1024**3:.1f}GB free at {output_dir} (below the "
                f"{MIN_FREE_BYTES / 1024**3:.0f}GB safety margin). Downloaded {downloaded} "
                f"this run ({skipped} already done). Free up space and re-run -- "
                "already-downloaded parts are skipped automatically."
            )
            return downloaded

        if dry_run:
            log(f"Would download i={i}: {url}")
            downloaded += 1
            continue

        tmp_path = output_dir / f".part-{i:04d}.tmp"
        headers_path = output_dir / f".part-{i:04d}.headers"
        cmd = [
            "curl", "-sS", "-L", "--fail",
            "-b", str(cookies_file), "-c", str(cookies_file),
            "--retry", "3", "--retry-delay", "5",
            "-D", str(headers_path),
            "-o", str(tmp_path),
            url,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0 or not tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
            headers_path.unlink(missing_ok=True)
            log(f"Stopping: curl failed for i={i} (exit {result.returncode}): {result.stderr.strip()}")
            return downloaded

        if not _looks_like_zip(tmp_path):
            tmp_path.unlink(missing_ok=True)
            headers_path.unlink(missing_ok=True)
            log(
                f"Stopping at i={i}: the response wasn't a zip file. This almost always "
                f"means the cookies in {cookies_file} are missing or expired -- Takeout "
                "serves an HTML sign-in page instead of an error when auth fails. "
                "Re-export cookies.txt from your browser and re-run; already-downloaded "
                "parts are skipped automatically."
            )
            return downloaded

        filename = _filename_from_headers(headers_path) or f"takeout-part-{i:04d}.zip"
        final_path = output_dir / filename
        tmp_path.rename(final_path)
        headers_path.unlink(missing_ok=True)
        state.mark_done(i, filename)
        state.save()
        downloaded += 1
        log(f"Downloaded i={i}: {filename} ({final_path.stat().st_size / 1024**2:.0f}MB)")

        if delay:
            time.sleep(delay)

    log(f"Done. Downloaded {downloaded} new part(s) this run; {skipped} already present.")
    return downloaded
