"""Orchestrates download + extract + delete in bounded-size batches, so the
full Takeout export never needs to fit on disk at once -- only one batch's
worth of zips does.

The tradeoff: extract resolves each photo's real date via a metadata
sidecar that Takeout can place in a *different* zip part than the photo
itself (see extractor.py). Batching processes and deletes each batch's
zips before later batches are even downloaded, so a sidecar that lands in
a later batch than its photo can no longer be matched -- that photo keeps
an approximate date permanently. Smaller batches shrink disk usage but
raise the odds of this; bigger batches do the opposite.
"""
import json
from pathlib import Path

from .extractor import TAKEOUT_ZIP_GLOB, run_extract
from .takeout_downloader import all_downloaded, index_of, run_download


class SyncState:
    """Tracks which URL indices have made it all the way through
    download -> extract -> zip deletion, across batches and across
    restarts -- needed because, unlike the download/extract state files,
    there's no file left on disk to check once a batch's zips are deleted."""

    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text()) if path.exists() else {}
        self.synced = set(data.get("synced", []))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"synced": sorted(self.synced)}, indent=2))


def run_sync(
    urls,
    cookies_file: Path,
    zips_dir: Path,
    output_dir: Path,
    batch_size=20,
    delay=1.0,
    log=print,
):
    zips_dir = Path(zips_dir)
    output_dir = Path(output_dir)
    zips_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    sync_state = SyncState(zips_dir / ".google_photos_sync_state.json")
    extract_state_path = output_dir / ".google_photos_export_state.json"

    pending = [u for u in urls if index_of(u) not in sync_state.synced]
    if not pending:
        log("Nothing to sync -- every URL is already fully downloaded, extracted, and cleaned up.")
        return 0

    total_batches = (len(pending) + batch_size - 1) // batch_size
    log(f"{len(pending)} part(s) left to sync, in {total_batches} batch(es) of up to {batch_size}.")

    synced_count = 0
    for batch_num in range(total_batches):
        batch = pending[batch_num * batch_size : (batch_num + 1) * batch_size]
        log(f"--- Batch {batch_num + 1}/{total_batches}: {len(batch)} part(s) ---")

        run_download(batch, cookies_file, zips_dir, delay=delay, log=log)

        if not all_downloaded(batch, zips_dir):
            log(
                "Stopping: not every part in this batch finished downloading (see the "
                "message above for why). Already-synced batches are skipped on re-run; "
                "fix the issue and re-run sync to pick up where this batch left off."
            )
            return synced_count

        run_extract(zips_dir, output_dir, extract_state_path, delete_zips_after=True, log=log)

        leftover = sorted(zips_dir.glob(TAKEOUT_ZIP_GLOB))
        if leftover:
            log(
                f"Stopping: {len(leftover)} zip(s) from this batch weren't fully confirmed "
                f"extracted and were left in place ({', '.join(p.name for p in leftover)}). "
                "Re-run sync once you've resolved this -- already-synced batches are skipped."
            )
            return synced_count

        for url in batch:
            sync_state.synced.add(index_of(url))
        sync_state.save()
        synced_count += len(batch)

    log(f"Done. Fully synced {synced_count} part(s) across {total_batches} batch(es).")
    return synced_count
