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

## google-photos-export

Extracts a [Google Photos Takeout](https://takeout.google.com) export into a
local folder, deduped by content and organized into `<year>/<month>/`
subfolders using each photo's real taken-date — no Google API or OAuth
credentials needed, since it works entirely from the zip file(s) Takeout
gives you.

Takeout splits a large export across multiple numbered zip parts by size,
not by album, so a photo's media file and its metadata sidecar (which
carries the actual date it was taken) can end up in different parts. Point
`--zips-dir` at the folder containing every part you've downloaded so far —
they're all indexed together before anything is extracted, so a sidecar in
one part can still resolve a photo in another.

```bash
google-photos-export extract --zips-dir ~/Downloads/takeout-zips \
    -o /Volumes/EXT_DRIVE/GooglePhotos
```

Safe to re-run: point `--zips-dir` at the same folder (plus any new parts
you've since downloaded) and already-extracted files and duplicate photos
(the same photo often appears in more than one album folder) are skipped, via
a state file (`<output-dir>/.google_photos_export_state.json` by default).
Add `--dry-run` to preview without writing anything.

Google also truncates long metadata filenames, so matching a photo to its
sidecar tries an exact match first, then a truncation-aware prefix match,
then falls back to the containing album's own date, and finally the zip
entry's own (export-time) timestamp as a last resort. The summary line at
the end reports how many files landed on an approximate date this way —
worth a look if precise dates matter, since re-running won't fix a file
that was already saved once a missing sidecar turns up in a later part.

Only files actually named like a Takeout part (`takeout-*.zip`) are ever
touched, so `--zips-dir` can safely point at a general-purpose folder like
`~/Downloads` -- other zips sitting there are ignored. Every run starts
with an audit report of what's in `--zips-dir`: any `.crdownload` files
(Chrome's marker for a download still in progress) alongside the zips
that are actually ready, and which one's up next. In-progress downloads
don't block anything -- whatever's ready gets processed regardless:

```
📋 Takeout zips audit — /Users/nostrame/Downloads
────────────────────────────────────────────────────────────
⏳ In-progress download(s): 1
   • takeout-20260703T151508Z-3-046.zip.crdownload
📦 Ready to process: 2
   • takeout-20260703T151508Z-3-044.zip
   • takeout-20260703T151508Z-3-045.zip
▶️  Next up: takeout-20260703T151508Z-3-044.zip
────────────────────────────────────────────────────────────
```

Free up space once you're done with the source zips by adding
`--delete-zips-after`: it deletes each zip whose photos/videos are all
confirmed saved to `--output-dir`, leaving alone any zip it can't fully
confirm (e.g. one from an interrupted run).

```bash
google-photos-export extract --zips-dir ~/Downloads/takeout-zips \
    -o /Volumes/EXT_DRIVE/GooglePhotos --delete-zips-after
```

Every zip that finishes processing (all its photos/videos confirmed saved)
has its filename recorded in the state file, whether or not
`--delete-zips-after` was used. If `--zips-dir` still contains a zip
matching a filename already recorded there, `extract` refuses to start at
all and tells you which one -- rather than silently redoing work, this
flags what's most likely a re-downloaded duplicate or a lingering copy you
forgot to clean up.

If you're downloading parts manually over time rather than scripting it,
`google-photos-export watch` saves you from re-running `extract` by hand
after every download — it prints the same audit report on a loop, processes
whatever's ready, and goes right back around (immediately if it just made
progress, otherwise after `--poll-interval` seconds):

```bash
google-photos-export watch --zips-dir ~/Downloads -o /Volumes/EXT_DRIVE/GooglePhotos
```

Runs until you stop it with Ctrl+C. Zips are always deleted once confirmed
extracted here — unlike plain `extract`, that's not optional, since a
processed zip left sitting in `--zips-dir` would immediately trip the
already-processed-zip guard on the next cycle.

Unlike plain `extract` (which refuses to process anything at all while any
re-downloaded duplicate is present, since you're watching it directly and
will see why), `watch` logs a warning and skips just that zip, processing
every other ready one normally — a hard stop makes no sense inside an
unattended loop, since retrying on a timer doesn't fix a duplicate sitting
there, and blocking everything else behind it would just mean a silent
stall until you happen to check on it.

### Downloading and syncing a large export

For a big export split into many parts, `google-photos-export download`
fetches every URL listed in a text file (one Takeout download URL per
line) using a browser-exported `cookies.txt` for auth — Takeout requires a
signed-in session, and silently serves an HTML sign-in page instead of an
error if the cookies are missing or expired, so every response is checked
to actually be a zip before being kept, stopping the whole run immediately
on the first one that isn't (rather than saving hundreds of broken files).

```bash
google-photos-export download --urls-file takeout_download_urls.txt \
    --cookies-file cookies.txt -o ~/Downloads/takeout-zips
```

Safe to re-run — already-downloaded parts (verified as real zips, tracked
in a state file) are skipped.

If the full export is too large to fit on disk all at once, `sync`
downloads, extracts, and deletes it in bounded-size batches instead —
combining `download` and `extract --delete-zips-after` so only one batch's
worth of zips ever sits on disk at a time:

```bash
google-photos-export sync --urls-file takeout_download_urls.txt \
    --cookies-file cookies.txt --zips-dir ~/Downloads/takeout-zips \
    -o /Volumes/EXT_DRIVE/GooglePhotos --batch-size 20
```

The tradeoff for the smaller footprint: a metadata sidecar that lands in a
*later* batch than its photo can no longer be matched once that batch's
zips are deleted, so that photo keeps an approximate date permanently.
Bigger `--batch-size` values use more scratch disk space but resolve more
sidecars. Safe to re-run or interrupt at any point — a batch only counts as
done once it's downloaded, extracted, and confirmed deleted.

### Backing up to S3

`google-photos-export backup` syncs `--output-dir` up to an S3 bucket and,
once a file is *confirmed* present there, can delete the local copy to
free up space:

```bash
google-photos-export backup -o /Volumes/EXT_DRIVE/GooglePhotos \
    --s3-uri s3://your-bucket/GooglePhotos --delete-after-sync
```

Confirmation comes only from parsing `aws s3 sync`'s own per-file
`upload: ... to ...` success lines (printed after each transfer actually
completes) — never just from the sync command exiting cleanly, since a
partial-failure run can still exit non-zero after successfully uploading
most files. `--delete` is never passed to the underlying `aws s3 sync`
call, so an object already in S3 is never removed just because its local
file is gone. Uses whatever AWS credentials/profile are already configured
in your shell — nothing AWS-specific is set up by this tool.

`--delete-after-sync` is off by default on both `backup` and the
continuous-loop `backup-watch` below — run without it first to watch the
state file (`<output-dir>/.google_photos_backup_state.json`) populate with
confirmed files, then add the flag once you trust it, since this deletes
your only local copy of the original photo.

Safe to run concurrently with `watch` writing new files into the same
folder: a file is only ever deleted once its `(size, mtime)` at deletion
time still matches what was recorded at confirmation time, so a file
`watch` is still writing (or one that lands after this cycle's `aws s3
sync` already started) simply isn't touched — it gets picked up and
confirmed on a later cycle instead.

For continuous backup alongside a running `watch`, use `backup-watch` in
its own terminal:

```bash
google-photos-export backup-watch -o /Volumes/EXT_DRIVE/GooglePhotos \
    --s3-uri s3://your-bucket/GooglePhotos --delete-after-sync
```

Runs until interrupted (Ctrl+C), printing the same audit-style report each
cycle, syncing whatever's new, and looping right back around immediately
if it made progress or waiting `--poll-interval` seconds (default 10) if
not.

Every `--audit-interval` seconds (default 300 = 5 min), it also
cross-checks that S3's actual object count is keeping pace with how many
files this tool has confirmed uploading in total — a running counter kept
separately from the per-cycle "confirmed but not yet deleted" tracking,
which empties out almost immediately with `--delete-after-sync` on and so
can't answer "how many have we ever confirmed" on its own:

```
🔍 Audit: confirmed 842 upload(s) total via this tool; S3 has 3915 object(s) under this prefix. ✅ Keeping pace.
```

S3 having *more* objects than that count is healthy and expected (files
from your manual syncs before this tool existed); S3 having *fewer* is the
signal worth investigating. Set `--audit-interval 0` to disable.

Browse what's been extracted with the same gallery viewer used by
`gmail-attachments`:

```bash
google-photos-export view --dir /Volumes/EXT_DRIVE/GooglePhotos
```

Open `http://127.0.0.1:5002`.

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
