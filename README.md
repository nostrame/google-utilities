# google-utilities

Utilities to manage Google services.

## gmail-attachments

Exports photo and video attachments from Gmail to a local folder (e.g. a
mounted external drive) so you can safely delete the originals from your
mailbox. Includes a small local gallery viewer to review what's been
downloaded, and a cleanup step to archive/trash/delete the source emails
afterward.

Nothing in this repo contains or requires any shared credentials — each
user authenticates with their own Google account via their own OAuth
client, generated in their own Google Cloud project.

### Setup

1. Create/select a project in the [Google Cloud Console](https://console.cloud.google.com).
2. **APIs & Services > Library** — enable the **Gmail API**.
3. **APIs & Services > Credentials > Create Credentials > OAuth client ID** —
   choose **Desktop app**, then download the resulting file and save it as
   `credentials.json` in your working directory (or anywhere, and pass
   `--credentials /path/to/it`).
4. Install the tool:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -e .
   ```

### Usage

Download attachments:

```bash
gmail-attachments download --output-dir /Volumes/EXT_DRIVE/GmailPhotos
```

The first run opens a browser window to authorize access; it stores a
`token.json` locally afterward so you won't need to log in again. Full
mail access (not just read-only) is requested up front, since `cleanup`
(below) needs it to archive/trash/delete messages.

Common options:

```bash
# Only messages in a date/time range
gmail-attachments download -o /Volumes/EXT_DRIVE/GmailPhotos \
    --start-datetime 2020-01-01 --end-datetime "2020-12-31 23:59:59"

# Only specific extensions, plus an extra raw Gmail search clause
gmail-attachments download -o /Volumes/EXT_DRIVE/GmailPhotos \
    -e jpg -e png --extra-query "from:someone@example.com"

# Shorthand for a full year or month instead of exact start/end datetimes
gmail-attachments download -o /Volumes/EXT_DRIVE/GmailPhotos --year 2005
gmail-attachments download -o /Volumes/EXT_DRIVE/GmailPhotos --month 2005-03

# See what would be downloaded without writing anything
gmail-attachments download -o /Volumes/EXT_DRIVE/GmailPhotos --dry-run
```

Note: Gmail's own search operators (`after:`/`before:`) only filter by
day. `--start-datetime`/`--end-datetime` additionally check each
message's exact timestamp, so time-of-day bounds are honored precisely.

Re-running the same command is safe and incremental — a state file
(`<output-dir>/.gmail_attachments_state.json` by default) tracks which
messages have been processed and a content hash of every saved file, so
already-downloaded messages are skipped and the same photo is never saved
twice even if it was attached to more than one email.

Files are saved into `<output-dir>/<year>/<month>/` subfolders (e.g.
`2005/03/2005-03-03_pic.gif`), matching the year/month grouping used
everywhere else in this tool. If you have files from before this was
added sitting flat in `<output-dir>`, migrate them in place:

```bash
gmail-attachments reorganize -o /Volumes/EXT_DRIVE/GmailPhotos --dry-run
gmail-attachments reorganize -o /Volumes/EXT_DRIVE/GmailPhotos
```

It moves each top-level file into the right `<year>/<month>/` folder
(using the state file's recorded date, or the file's own modified time
as a fallback for anything not tracked there) and updates the state
file's paths to match, so cleanup history and dedup hashes aren't lost.
Safe to re-run — it only ever looks at files still sitting at the top
level.

Video formats that don't play natively in a browser or on macOS are
converted to `.mp4` automatically as they're downloaded: `.wmv`, `.avi`,
`.mpg`/`.mpeg`, and the pre-smartphone digicam/camcorder-era formats
`.rm`/`.rmvb` (RealMedia), `.dv` (raw DV/MiniDV), `.mod`/`.tod`
(JVC/Panasonic hard-disk camcorders), `.vob` (DVD-Video), `.qt` (older
QuickTime), and `.divx`. Requires [ffmpeg](https://ffmpeg.org) —
`brew install ffmpeg`; if it's missing, the original file is kept as-is
and a one-time warning is logged. For files downloaded before this
existed, convert them in place:

```bash
gmail-attachments convert-videos -o /Volumes/EXT_DRIVE/GmailPhotos --dry-run
gmail-attachments convert-videos -o /Volumes/EXT_DRIVE/GmailPhotos
```

Browse what's been downloaded so far:

```bash
gmail-attachments view --dir /Volumes/EXT_DRIVE/GmailPhotos
```

Open `http://127.0.0.1:5000` — photos and videos are grouped into
year/month sections, oldest to newest. Click anything to browse it full
size in a lightbox (arrow keys or the on-screen arrows move between
items, videos play with controls, Escape closes it). A **"Show"**
dropdown filters to All/Photos/Videos only, and a **"Jump to"** dropdown
jumps straight to any month. **Auto-refresh** is off by default; switch
it to every 5s/30s/1min if you want to leave the page open while
`download` runs in another terminal.

Once you've reviewed the photos, decide what to do with the source
emails:

```bash
gmail-attachments cleanup --output-dir /Volumes/EXT_DRIVE/GmailPhotos
```

This walks through each downloaded message one at a time, showing its
subject/sender/date and which file(s) came from it, and asks:

- `k` — keep, do nothing (won't be asked again)
- `a` — archive (removes the Inbox label; stays in All Mail, fully reversible)
- `t` — trash (recoverable from Gmail's Trash for ~30 days)
- `q` — quit; anything not yet decided is asked again next run

Permanent deletion is off by default. Pass `--allow-permanent-delete` to
add a `d` option, which additionally requires typing `DELETE` to confirm
— there's no way to trigger it by accident. Add `--dry-run` to preview
without changing anything.

Want to blast through everything without reviewing each one? Add
`--auto-trash`:

```bash
gmail-attachments cleanup -o /Volumes/EXT_DRIVE/GmailPhotos --auto-trash
```

Trashes every pending email automatically, no prompts, pausing `--delay`
seconds (default `0.3`) between each Gmail API call to stay clear of
rate limits when processing a lot of messages back to back. Only trashes
(recoverable ~30 days) — never permanently deletes — and works with
`--dry-run` too. Not compatible with `--web`.

Prefer to see the actual photos instead of judging by filename? Add
`--web`:

```bash
gmail-attachments cleanup -o /Volumes/EXT_DRIVE/GmailPhotos --web --allow-permanent-delete
```

Opens a local page at `http://127.0.0.1:5001` with one card per pending
email — subject, sender, date, combined attachment size, a direct
**"Open in Gmail"** link, and the actual downloaded photo(s)/video(s)
from that message — with Keep/Archive/Trash buttons. A **"Sort by"**
dropdown reorders by date, size (largest first, to prioritize the
biggest space users), or sender. With `--allow-permanent-delete`, a
Delete button appears that opens a confirmation modal — nothing is sent
until you click through it. Same rules as the terminal version: nothing
is skipped silently, and `--dry-run` works here too.

### Configuration via environment variables

All paths can also be set via env vars instead of flags:

- `GMAIL_ATTACHMENTS_DIR`
- `GMAIL_CREDENTIALS_PATH`
- `GMAIL_TOKEN_PATH`

### Security

`credentials.json`, `token.json`, and `*.gmail_attachments_state.json` are
gitignored. Never commit or share them — they grant access to your Gmail
account.

## google-storage-usage

One-off command that prints your total Google Account storage usage. It
uses the Drive API's `about.get`, which reports the pooled quota shared
across Gmail, Drive, and Photos combined — not just Drive — so it's the
one number to watch as you delete things from any of those services.

Requires the **Drive API** enabled on the same Google Cloud project as
`gmail-attachments` (APIs & Services > Library > enable "Google Drive
API"), reusing the same `credentials.json`. It authorizes with its own
read-only scope and its own token file (`storage_token.json`), separate
from `gmail-attachments`' token, since it only needs metadata access.

```bash
google-storage-usage
```

```
Total usage (Gmail + Drive + Photos): 15.00 GB
  of which Drive: 2.10 GB
  of which Gmail + Photos: 12.90 GB
Quota: 15.00 GB (100.0% used)
```
