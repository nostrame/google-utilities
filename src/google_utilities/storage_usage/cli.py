"""One-off command: print your Google Account's total storage usage.

The Drive API's `about.get` reports the pooled quota shared across Gmail,
Drive, and Photos -- not just Drive -- so it's the single number to watch
as you delete things across any of those services."""
from pathlib import Path

import click

from .auth import get_drive_service


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.2f} {unit}"
        n /= 1024
    return f"{n:.2f} PB"


@click.command()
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
    envvar="STORAGE_TOKEN_PATH",
    default="storage_token.json",
    show_default=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Path to store/read the OAuth token generated on first run.",
)
def storage_usage(credentials, token):
    """Print total Google Account storage usage (Gmail + Drive + Photos combined)."""
    service = get_drive_service(credentials, token)
    quota = service.about().get(fields="storageQuota").execute().get("storageQuota", {})

    usage = int(quota.get("usage", 0))
    usage_in_drive = int(quota.get("usageInDrive", 0))
    limit = quota.get("limit")

    click.echo(f"Total usage (Gmail + Drive + Photos): {human_bytes(usage)}")
    click.echo(f"  of which Drive: {human_bytes(usage_in_drive)}")
    click.echo(f"  of which Gmail + Photos: {human_bytes(usage - usage_in_drive)}")
    if limit:
        limit = int(limit)
        click.echo(f"Quota: {human_bytes(limit)} ({usage / limit * 100:.1f}% used)")
    else:
        click.echo("Quota: unlimited")


if __name__ == "__main__":
    storage_usage()
