# google-utilities

Personal CLI tools: Gmail attachment export, Google Photos Takeout export, Google storage usage.

## Setup (one-time)

1. [Google Cloud Console](https://console.cloud.google.com) → enable **Gmail API** and **Drive API** on a project.
2. **APIs & Services > Credentials > Create Credentials > OAuth client ID** → **Desktop app** → download → save as `credentials.json` in this repo's root.
3. Install:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -e .
   ```

First run of `gmail-attachments` or `google-storage-usage` opens a browser to authorize and caches a token — you won't be prompted again.

## gmail-attachments

```bash
# 1. Download attachments (safe to re-run — skips what's already saved)
gmail-attachments download -o /Volumes/EXT_DRIVE/GmailPhotos

# 2. Browse them at http://127.0.0.1:5000
gmail-attachments view --dir /Volumes/EXT_DRIVE/GmailPhotos

# 3. Once reviewed, decide what to do with the source emails (one card per email,
#    Keep/Archive/Trash/Delete buttons) at http://127.0.0.1:5001
gmail-attachments cleanup -o /Volumes/EXT_DRIVE/GmailPhotos --web --allow-permanent-delete
```

Useful flags for `download`:

| Flag | Effect |
|---|---|
| `--dry-run` | preview, don't write anything |
| `--year 2005` / `--month 2005-03` | limit to a year/month |
| `--start-datetime … --end-datetime …` | exact range, time-of-day precise |
| `-e jpg -e png` | only specific extensions |
| `--extra-query "from:x@y.com"` | raw Gmail search filter |

Useful flags for `cleanup`:

| Flag | Effect |
|---|---|
| `--dry-run` | preview, don't change anything |
| `--auto-trash` | trash everything pending, no prompts (terminal mode only) |
| `--allow-permanent-delete` | adds a delete option (requires typing `DELETE` to confirm) |
| (no `--web`) | terminal prompt (`k`/`a`/`t`/`q`) instead of the browser UI |

One-off maintenance commands (only needed once, if ever):

```bash
gmail-attachments reorganize -o /Volumes/EXT_DRIVE/GmailPhotos      # sort old flat files into year/month folders
gmail-attachments convert-videos -o /Volumes/EXT_DRIVE/GmailPhotos  # convert old .wmv/.avi/etc to .mp4 (needs ffmpeg: brew install ffmpeg)
```

## google-photos-export

Extracts a [Google Photos Takeout](https://takeout.google.com) export (zip files) into `/Volumes/EXT_DRIVE/GooglePhotos`, deduped and sorted into `<year>/<month>/` folders. No credentials needed.

```bash
# Already have all the zips downloaded to a folder? Just extract:
google-photos-export extract --zips-dir ~/Downloads/takeout-zips \
    -o /Volumes/EXT_DRIVE/GooglePhotos --delete-zips-after

# Downloading zips manually over time? Leave this running — it picks up
# each new zip as it finishes downloading and deletes it once extracted.
google-photos-export watch --zips-dir ~/Downloads -o /Volumes/EXT_DRIVE/GooglePhotos

# Browse what's extracted at http://127.0.0.1:5002
google-photos-export view --dir /Volumes/EXT_DRIVE/GooglePhotos
```

### Downloading straight from Takeout (skip manual downloads)

Needs a text file of Takeout download URLs (one per line) and a browser-exported `cookies.txt` (must be logged into the Google account in that browser).

```bash
# Download only
google-photos-export download --urls-file takeout_download_urls.txt \
    --cookies-file cookies.txt -o ~/Downloads/takeout-zips

# Or, if the full export won't fit on disk at once: download + extract + delete
# in batches so only one batch's zips ever sit on disk at a time.
google-photos-export sync --urls-file takeout_download_urls.txt \
    --cookies-file cookies.txt --zips-dir ~/Downloads/takeout-zips \
    -o /Volumes/EXT_DRIVE/GooglePhotos --batch-size 20
```

### Backing up to S3

```bash
# One-off sync
google-photos-export backup -o /Volumes/EXT_DRIVE/GooglePhotos \
    --s3-uri s3://your-bucket/GooglePhotos --delete-after-sync

# Or leave running alongside `watch`, syncing new files as they land
google-photos-export backup-watch -o /Volumes/EXT_DRIVE/GooglePhotos \
    --s3-uri s3://your-bucket/GooglePhotos --delete-after-sync
```

Run once *without* `--delete-after-sync` first to confirm uploads are landing before you let it delete local copies. Uses whatever AWS credentials are already set up in your shell.

## google-storage-usage

```bash
google-storage-usage
```

Prints combined Gmail + Drive + Photos quota usage (they share one pool) using the same `credentials.json` as `gmail-attachments`.

## Never commit

`credentials.json`, `token.json`, `storage_token.json`, `cookies.txt`, `takeout_download_urls.txt`, and `*_state.json` files are all gitignored — each one grants access to your Google account or contains personal data.
