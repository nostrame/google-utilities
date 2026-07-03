"""Command-line entry point: `gmail-attachments download`, `cleanup`,
`reorganize`, `convert-videos`, and `view`."""
import calendar
from datetime import datetime
from pathlib import Path

import click

from .auth import get_gmail_service
from .downloader import DEFAULT_EXTENSIONS, run_download


@click.group()
def cli():
    """Export Gmail attachments to a local folder before you delete the originals."""


@cli.command("download")
@click.option(
    "--output-dir",
    "-o",
    envvar="GMAIL_ATTACHMENTS_DIR",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Folder to save attachments into (e.g. a mounted external drive).",
)
@click.option(
    "--credentials",
    envvar="GMAIL_CREDENTIALS_PATH",
    default="credentials.json",
    show_default=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Path to your OAuth client file from Google Cloud Console.",
)
@click.option(
    "--token",
    envvar="GMAIL_TOKEN_PATH",
    default="token.json",
    show_default=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Path to store/read the OAuth token generated on first run.",
)
@click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Tracks processed messages/hashes so re-runs resume safely "
    "(default: <output-dir>/.gmail_attachments_state.json).",
)
@click.option(
    "--start-datetime",
    type=click.DateTime(formats=["%Y-%m-%d", "%Y-%m-%d %H:%M:%S"]),
    default=None,
    help="Only include messages sent at/after this date (or 'YYYY-MM-DD HH:MM:SS').",
)
@click.option(
    "--end-datetime",
    type=click.DateTime(formats=["%Y-%m-%d", "%Y-%m-%d %H:%M:%S"]),
    default=None,
    help="Only include messages sent at/before this date (or 'YYYY-MM-DD HH:MM:SS').",
)
@click.option(
    "--year",
    type=int,
    default=None,
    help="Shorthand for the full calendar year, e.g. --year 2005. "
    "Cannot be combined with --month/--start-datetime/--end-datetime.",
)
@click.option(
    "--month",
    type=click.DateTime(formats=["%Y-%m"]),
    default=None,
    help="Shorthand for a full calendar month, e.g. --month 2005-03. "
    "Cannot be combined with --year/--start-datetime/--end-datetime.",
)
@click.option(
    "--extension",
    "-e",
    "extensions",
    multiple=True,
    help=f"File extension to include (repeatable). Default: {', '.join(DEFAULT_EXTENSIONS)}.",
)
@click.option(
    "--extra-query",
    default=None,
    help="Additional raw Gmail search query, ANDed with the rest "
    "(e.g. 'from:someone@example.com').",
)
@click.option(
    "--dry-run", is_flag=True, help="List what would be saved without writing files or state."
)
def download(
    output_dir,
    credentials,
    token,
    state_file,
    start_datetime,
    end_datetime,
    year,
    month,
    extensions,
    extra_query,
    dry_run,
):
    """Download photo and video attachments from Gmail into OUTPUT_DIR.

    Gmail's search operators only filter by day; --start-datetime/--end-datetime
    additionally check each message's exact timestamp for time-of-day precision.
    """
    if sum(x is not None for x in (year, month)) + bool(start_datetime or end_datetime) > 1:
        raise click.UsageError(
            "--year, --month, and --start-datetime/--end-datetime are mutually exclusive."
        )

    if year is not None:
        start_datetime = datetime(year, 1, 1)
        end_datetime = datetime(year, 12, 31, 23, 59, 59)
    elif month is not None:
        last_day = calendar.monthrange(month.year, month.month)[1]
        start_datetime = month.replace(day=1, hour=0, minute=0, second=0)
        end_datetime = month.replace(day=last_day, hour=23, minute=59, second=59)

    service = get_gmail_service(credentials, token)
    state_path = state_file or (output_dir / ".gmail_attachments_state.json")
    run_download(
        service=service,
        output_dir=output_dir,
        state_path=state_path,
        extensions=list(extensions) or None,
        start_datetime=start_datetime,
        end_datetime=end_datetime,
        extra_query=extra_query,
        dry_run=dry_run,
        log=click.echo,
    )


@cli.command("cleanup")
@click.option(
    "--output-dir",
    "-o",
    envvar="GMAIL_ATTACHMENTS_DIR",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Same folder used for `download` -- used to locate the state file.",
)
@click.option(
    "--credentials",
    envvar="GMAIL_CREDENTIALS_PATH",
    default="credentials.json",
    show_default=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Path to your OAuth client file from Google Cloud Console.",
)
@click.option(
    "--token",
    envvar="GMAIL_TOKEN_PATH",
    default="token.json",
    show_default=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Path to store/read the OAuth token generated on first run.",
)
@click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Defaults to <output-dir>/.gmail_attachments_state.json.",
)
@click.option(
    "--allow-permanent-delete",
    is_flag=True,
    help="Unlock the permanent-delete choice in the prompt (in addition to keep/archive/trash). "
    "Permanent delete still requires typing DELETE to confirm.",
)
@click.option(
    "--dry-run", is_flag=True, help="Show what would happen without changing Gmail or state."
)
@click.option(
    "--web",
    is_flag=True,
    help="Review in a local web page (grouped by email, with the actual photos shown) "
    "instead of the terminal prompt.",
)
@click.option("--host", default="127.0.0.1", show_default=True, help="Only used with --web.")
@click.option("--port", default=5001, show_default=True, help="Only used with --web.")
@click.option(
    "--auto-trash",
    is_flag=True,
    help="Skip the prompt and automatically trash every pending email, no review. "
    "Not compatible with --web.",
)
@click.option(
    "--delay",
    type=float,
    default=0.3,
    show_default=True,
    help="Seconds to pause between Gmail API calls with --auto-trash, to avoid rate limits.",
)
def cleanup(
    output_dir,
    credentials,
    token,
    state_file,
    allow_permanent_delete,
    dry_run,
    web,
    host,
    port,
    auto_trash,
    delay,
):
    """Review already-downloaded messages one by one and decide whether to
    keep, archive, trash, or (optionally) permanently delete each source email.

    Run this after `download` -- and ideally after reviewing the photos with
    `view` -- so mailbox changes only happen once you've actually looked.
    """
    if web and auto_trash:
        raise click.UsageError("--auto-trash cannot be combined with --web.")

    service = get_gmail_service(credentials, token)
    state_path = state_file or (output_dir / ".gmail_attachments_state.json")

    if web:
        from .web_cleanup import run_web_cleanup

        run_web_cleanup(
            service=service,
            output_dir=output_dir,
            state_path=state_path,
            allow_permanent_delete=allow_permanent_delete,
            dry_run=dry_run,
            host=host,
            port=port,
            log=click.echo,
        )
    elif auto_trash:
        from .cleanup import run_auto_trash

        run_auto_trash(
            service=service,
            state_path=state_path,
            dry_run=dry_run,
            delay=delay,
            log=click.echo,
        )
    else:
        from .cleanup import run_cleanup

        run_cleanup(
            service=service,
            state_path=state_path,
            allow_permanent_delete=allow_permanent_delete,
            dry_run=dry_run,
            log=click.echo,
        )


@cli.command("reorganize")
@click.option(
    "--output-dir",
    "-o",
    envvar="GMAIL_ATTACHMENTS_DIR",
    required=True,
    type=click.Path(file_okay=False, exists=True, path_type=Path),
    help="Same folder used for `download`.",
)
@click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Defaults to <output-dir>/.gmail_attachments_state.json.",
)
@click.option(
    "--dry-run", is_flag=True, help="Show what would move without touching any files."
)
def reorganize(output_dir, state_file, dry_run):
    """Move attachments currently sitting flat in OUTPUT_DIR into
    <year>/<month>/ subfolders, matching how `download` now organizes new
    files. Safe to re-run -- only moves files still sitting at the top level.
    """
    from .reorganize import run_reorganize

    state_path = state_file or (output_dir / ".gmail_attachments_state.json")
    run_reorganize(output_dir, state_path, dry_run=dry_run, log=click.echo)


@cli.command("convert-videos")
@click.option(
    "--output-dir",
    "-o",
    envvar="GMAIL_ATTACHMENTS_DIR",
    required=True,
    type=click.Path(file_okay=False, exists=True, path_type=Path),
    help="Same folder used for `download`.",
)
@click.option(
    "--state-file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Defaults to <output-dir>/.gmail_attachments_state.json.",
)
@click.option(
    "--dry-run", is_flag=True, help="Show what would convert without touching any files."
)
def convert_videos(output_dir, state_file, dry_run):
    """Convert video files in OUTPUT_DIR that don't play natively in a
    browser (.wmv, .avi, .mpg/.mpeg, .rm/.rmvb, .dv, .mod/.tod, .vob, .qt,
    .divx) to .mp4 via ffmpeg. New downloads are converted automatically
    as they land -- this is only for files downloaded before that
    existed. Requires ffmpeg (`brew install ffmpeg`).
    """
    from .video_convert import run_convert_videos

    state_path = state_file or (output_dir / ".gmail_attachments_state.json")
    run_convert_videos(output_dir, state_path, dry_run=dry_run, log=click.echo)


@cli.command("view")
@click.option(
    "--dir",
    "-d",
    "directory",
    envvar="GMAIL_ATTACHMENTS_DIR",
    required=True,
    type=click.Path(file_okay=False, exists=True, path_type=Path),
    help="Folder of downloaded attachments to browse.",
)
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=5000, show_default=True)
def view(directory, host, port):
    """Serve a local gallery of DIRECTORY to review photos/videos before deleting them from Gmail."""
    from .viewer import run_viewer

    run_viewer(directory, host, port)


if __name__ == "__main__":
    cli()
