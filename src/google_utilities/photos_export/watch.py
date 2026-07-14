"""Continuously watches --zips-dir for Takeout parts and processes them as
they arrive, instead of a single one-shot extract call.

Each cycle runs the normal extract pass (which reports on and processes
every takeout-*.zip currently sitting in the folder, in the same serial,
one-zip-at-a-time-finished fashion extract always has -- see
`_finish_confirmed_zips` in extractor.py) with deletion forced on, since
otherwise a processed zip would still be sitting there on the next cycle
and immediately trip extract's already-processed-zip guard. If that pass
made progress, the loop goes right back around in case more arrived while
it worked; if not (nothing ready, or waiting on in-progress downloads), it
sleeps for --poll-interval before checking again. Runs until interrupted.

A re-downloaded duplicate zip (already fully processed in a prior run) is
skipped with a warning rather than stalling the whole loop -- unlike
one-shot `extract`'s default hard stop, retrying on a timer does nothing
to fix a duplicate sitting there, so blocking every other ready zip behind
it indefinitely would just mean a silent stall until someone notices.
"""
import time
from pathlib import Path

from .extractor import run_extract


def run_watch(zips_dir: Path, output_dir: Path, state_path: Path, poll_interval=30, log=print):
    zips_dir = Path(zips_dir)
    log(f"👀 Watching {zips_dir} for Takeout zips. Press Ctrl+C to stop.\n")
    try:
        while True:
            saved = run_extract(
                zips_dir,
                output_dir,
                state_path,
                delete_zips_after=True,
                skip_duplicate_zips=True,
                log=log,
            )
            if saved > 0:
                log("🔁 Made progress -- checking again right away.\n")
                continue
            log(f"⏱️  Nothing new processed -- checking again in {poll_interval}s.\n")
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        log("\n🛑 Stopped watching.")
