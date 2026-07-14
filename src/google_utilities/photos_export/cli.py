"""Command-line entry point: `google-photos-export download`, `extract`,
`sync`, `watch`, `backup`, `backup-watch`, and `view`."""
from pathlib import Path

import click


@click.group()
def cli():
    """Extract Google Photos Takeout zip(s) into a deduped, year/month-organized folder."""


@cli.command("download")
@click.option(
    "--urls-file",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Text file of Takeout download URLs, one per line.",
)
@click.option(
    "--cookies-file",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Netscape-format cookies.txt exported from your browser while signed into "
    "the Google account that owns this export (e.g. via a 'cookies.txt' export "
    "extension). Needed because Takeout requires an authenticated session.",
)
@click.option(
    "--output-dir",
    "-o",
    envvar="GOOGLE_PHOTOS_ZIPS_DIR",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Folder to save the downloaded zip parts into -- this becomes --zips-dir for `extract`.",
)
@click.option(
    "--delay",
    type=float,
    default=1.0,
    show_default=True,
    help="Seconds to pause between downloads.",
)
@click.option(
    "--dry-run", is_flag=True, help="List what would be downloaded without fetching anything."
)
def download(urls_file, cookies_file, output_dir, delay, dry_run):
    """Download every Takeout zip part listed in URLS-FILE into OUTPUT-DIR.

    Safe to re-run -- already-downloaded parts (verified as real zip files,
    tracked in a state file) are skipped. Stops immediately, rather than
    saving hundreds of broken files, if a response isn't actually a zip
    (almost always stale cookies) or if free disk space drops too low.
    """
    from .takeout_downloader import read_urls_file, run_download

    urls = read_urls_file(urls_file)
    run_download(urls, cookies_file, output_dir, delay=delay, dry_run=dry_run, log=click.echo)


@cli.command("extract")
@click.option(
    "--zips-dir",
    envvar="GOOGLE_PHOTOS_ZIPS_DIR",
    required=True,
    type=click.Path(file_okay=False, exists=True, path_type=Path),
    help="Folder containing the Takeout zip file(s). Only files matching "
    "takeout-*.zip are touched, so it's safe to point this at a "
    "general-purpose folder like ~/Downloads -- other zips sitting there "
    "are ignored (and never a candidate for --delete-zips-after). All "
    "matching zips are indexed together, since Takeout can split a photo "
    "from its metadata sidecar across parts -- point this at the folder "
    "containing every part downloaded so far.",
)
@click.option(
    "--output-dir",
    "-o",
    envvar="GOOGLE_PHOTOS_EXPORT_DIR",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Folder to extract photos/videos into (e.g. a mounted external drive).",
)
@click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Tracks extracted entries/hashes so re-runs resume safely "
    "(default: <output-dir>/.google_photos_export_state.json).",
)
@click.option(
    "--dry-run", is_flag=True, help="List what would be extracted without writing anything."
)
@click.option(
    "--delete-zips-after",
    is_flag=True,
    help="After extraction, delete each zip in ZIPS-DIR whose photos/videos are all "
    "confirmed saved in OUTPUT-DIR. A zip with any entry not yet confirmed (e.g. its "
    "sidecar hasn't arrived in a later part yet, or the run was interrupted) is left "
    "alone. Combine with --dry-run to preview which zips would be deleted.",
)
def extract(zips_dir, output_dir, state_file, dry_run, delete_zips_after):
    """Extract every photo/video from the Takeout zip(s) in ZIPS-DIR into
    OUTPUT-DIR, deduped by content hash and organized into <year>/<month>/
    subfolders using each photo's real taken-date.

    Safe to re-run as more Takeout parts are downloaded -- always point
    --zips-dir at the folder containing all parts so far; already-extracted
    entries and duplicate photos are skipped automatically.
    """
    from .extractor import run_extract

    state_path = state_file or (output_dir / ".google_photos_export_state.json")
    run_extract(
        zips_dir,
        output_dir,
        state_path,
        dry_run=dry_run,
        delete_zips_after=delete_zips_after,
        log=click.echo,
    )


@cli.command("sync")
@click.option(
    "--urls-file",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Text file of Takeout download URLs, one per line.",
)
@click.option(
    "--cookies-file",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Netscape-format cookies.txt exported from your browser while signed into "
    "the Google account that owns this export.",
)
@click.option(
    "--zips-dir",
    envvar="GOOGLE_PHOTOS_ZIPS_DIR",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Scratch folder for each batch's zips -- only ever holds one batch at a "
    "time, since every zip is deleted right after it's extracted.",
)
@click.option(
    "--output-dir",
    "-o",
    envvar="GOOGLE_PHOTOS_EXPORT_DIR",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Folder to extract photos/videos into (e.g. a mounted external drive).",
)
@click.option(
    "--batch-size",
    type=int,
    default=20,
    show_default=True,
    help="How many parts to download before extracting and deleting them. Bigger "
    "batches use more scratch disk space but let more cross-part metadata sidecars "
    "resolve, giving more photos a precise (rather than approximate) date.",
)
@click.option(
    "--delay",
    type=float,
    default=1.0,
    show_default=True,
    help="Seconds to pause between downloads.",
)
def sync(urls_file, cookies_file, zips_dir, output_dir, batch_size, delay):
    """Download, extract, and clean up every part in URLS-FILE in
    batches of --batch-size, so the full export never needs to fit on
    disk at once -- only one batch's worth of zips does.

    Safe to re-run or interrupt -- a batch is only marked done once its
    zips are downloaded, extracted, and confirmed deleted; anything before
    that point is retried from scratch on the next run, and completed
    batches are skipped.
    """
    from .sync import run_sync
    from .takeout_downloader import read_urls_file

    urls = read_urls_file(urls_file)
    run_sync(
        urls,
        cookies_file,
        zips_dir,
        output_dir,
        batch_size=batch_size,
        delay=delay,
        log=click.echo,
    )


@cli.command("watch")
@click.option(
    "--zips-dir",
    envvar="GOOGLE_PHOTOS_ZIPS_DIR",
    required=True,
    type=click.Path(file_okay=False, exists=True, path_type=Path),
    help="Folder to watch for Takeout zip file(s), e.g. ~/Downloads. Only files "
    "matching takeout-*.zip are touched.",
)
@click.option(
    "--output-dir",
    "-o",
    envvar="GOOGLE_PHOTOS_EXPORT_DIR",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Folder to extract photos/videos into (e.g. a mounted external drive).",
)
@click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Defaults to <output-dir>/.google_photos_export_state.json.",
)
@click.option(
    "--poll-interval",
    type=float,
    default=30.0,
    show_default=True,
    help="Seconds to wait before checking again when there's nothing new to process.",
)
def watch(zips_dir, output_dir, state_file, poll_interval):
    """Keep watching ZIPS-DIR and process Takeout zips as they land, instead
    of a single one-shot run.

    Prints an audit report (in-progress .crdownload downloads and ready
    zips) every cycle, processes whatever's ready, then immediately checks
    again if that made progress or waits --poll-interval seconds if not.
    Zips are always deleted once confirmed extracted -- unlike `extract`,
    this isn't optional here, since a processed zip left in place would
    immediately trip the already-processed-zip guard on the next cycle.

    Runs until interrupted (Ctrl+C).
    """
    from .watch import run_watch

    state_path = state_file or (output_dir / ".google_photos_export_state.json")
    run_watch(zips_dir, output_dir, state_path, poll_interval=poll_interval, log=click.echo)


@cli.command("backup")
@click.option(
    "--output-dir",
    "-o",
    envvar="GOOGLE_PHOTOS_EXPORT_DIR",
    required=True,
    type=click.Path(file_okay=False, exists=True, path_type=Path),
    help="Folder of extracted photos to back up -- the same --output-dir used by "
    "extract/watch. Must already exist: if this points at an unmounted external "
    "drive, mount it first rather than risk silently treating an empty local "
    "stand-in folder as the real thing.",
)
@click.option(
    "--s3-uri",
    envvar="GOOGLE_PHOTOS_S3_URI",
    required=True,
    type=str,
    help="Destination, e.g. s3://photos-874171486371-us-east-1-an/GooglePhotos. Uses "
    "whatever AWS credentials/profile are already configured in your shell "
    "environment -- nothing AWS-specific is configured here. --delete is never "
    "passed to the underlying aws s3 sync call, so an object already in S3 is "
    "never removed just because its local file is gone.",
)
@click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Tracks which files are confirmed uploaded (default: "
    "<output-dir>/.google_photos_backup_state.json).",
)
@click.option(
    "--delete-after-sync",
    is_flag=True,
    help="Delete local files once confirmed present in S3 -- confirmation comes only "
    "from parsing aws s3 sync's own per-file 'upload: ... to ...' success lines, "
    "never just from the sync command exiting 0. Off by default; run without this "
    "flag first to see what gets confirmed before opting into deleting your only "
    "local copy.",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Preview what would be uploaded (passes --dryrun to aws s3 sync); records no "
    "state and deletes nothing.",
)
def backup(output_dir, s3_uri, state_file, delete_after_sync, dry_run):
    """Sync OUTPUT-DIR's extracted photos/videos up to S3-URI, then optionally
    delete local files once confirmed present in S3.

    Safe to run concurrently with `watch` writing new files into the same
    folder -- deletion is gated on a size/mtime fingerprint re-checked
    immediately before removing each file, not just on it having been
    confirmed at some point.
    """
    from .backup import STATE_FILENAME, run_s3_sync_cycle

    state_path = state_file or (output_dir / STATE_FILENAME)
    run_s3_sync_cycle(
        output_dir,
        s3_uri,
        state_path,
        delete_after_sync=delete_after_sync,
        dry_run=dry_run,
        log=click.echo,
    )


@cli.command("backup-watch")
@click.option(
    "--output-dir",
    "-o",
    envvar="GOOGLE_PHOTOS_EXPORT_DIR",
    required=True,
    type=click.Path(file_okay=False, exists=True, path_type=Path),
    help="Folder of extracted photos to back up -- same --output-dir used by "
    "extract/watch. Must already exist.",
)
@click.option(
    "--s3-uri",
    envvar="GOOGLE_PHOTOS_S3_URI",
    required=True,
    type=str,
    help="Destination, e.g. s3://photos-874171486371-us-east-1-an/GooglePhotos.",
)
@click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Defaults to <output-dir>/.google_photos_backup_state.json.",
)
@click.option(
    "--delete-after-sync",
    is_flag=True,
    help="Delete confirmed-synced local files every cycle. Off by default -- unlike "
    "`watch`'s zip deletion (which is forced on because a leftover processed zip "
    "would break that loop's own progress detection), leaving synced photos in "
    "place here causes no correctness problem, so this stays an explicit opt-in "
    "given it deletes the only local copy of the original photo.",
)
@click.option(
    "--poll-interval",
    type=float,
    default=10.0,
    show_default=True,
    help="Seconds to wait before checking again when there's nothing new to sync.",
)
@click.option(
    "--audit-interval",
    type=float,
    default=300.0,
    show_default=True,
    help="How often to cross-check that S3's actual object count is keeping pace with "
    "how many files this tool has confirmed uploading in total -- a sanity check, "
    "since the confirmed-synced state itself clears out almost immediately with "
    "--delete-after-sync on. Set to 0 to disable.",
)
def backup_watch(output_dir, s3_uri, state_file, delete_after_sync, poll_interval, audit_interval):
    """Keep syncing OUTPUT-DIR to S3-URI as `extract`/`watch` add new files,
    instead of a single one-shot run.

    Runs until interrupted (Ctrl+C). Meant to run in its own terminal
    alongside `watch` against the same --output-dir.
    """
    from .backup import STATE_FILENAME, run_s3_sync_watch

    state_path = state_file or (output_dir / STATE_FILENAME)
    run_s3_sync_watch(
        output_dir,
        s3_uri,
        state_path,
        delete_after_sync=delete_after_sync,
        poll_interval=poll_interval,
        audit_interval=audit_interval,
        log=click.echo,
    )


@cli.command("view")
@click.option(
    "--dir",
    "-d",
    "directory",
    envvar="GOOGLE_PHOTOS_EXPORT_DIR",
    required=True,
    type=click.Path(file_okay=False, exists=True, path_type=Path),
    help="Folder of extracted photos to browse.",
)
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=5002, show_default=True)
def view(directory, host, port):
    """Serve a local gallery of DIRECTORY to review extracted photos/videos."""
    from ..gmail_attachments.viewer import run_viewer

    run_viewer(directory, host, port, title="Google Photos Export")


if __name__ == "__main__":
    cli()
