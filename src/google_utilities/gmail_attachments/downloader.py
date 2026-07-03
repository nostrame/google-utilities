"""Core download orchestration: builds the Gmail search query, walks
matching messages, and writes new attachments to disk while skipping
anything already seen (by message id or by attachment content hash)."""
import hashlib
import re
from datetime import datetime, timedelta
from pathlib import Path

from .fsutil import unique_path, year_month_dir
from .gmail_client import get_attachment_bytes, get_message, iter_message_ids
from .state import DownloadState
from .video_convert import convert_to_mp4

IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "gif", "heic", "webp"]
VIDEO_EXTENSIONS = [
    "mp4", "mov", "avi", "wmv", "flv", "webm", "mkv", "m4v",
    "3gp", "3g2", "mpg", "mpeg", "ogv", "m2ts", "mts", "asf",
    # Pre-smartphone digicam/camcorder era: RealMedia, raw DV (MiniDV),
    # JVC/Panasonic hard-disk camcorder dumps, DVD-Video streams, older
    # Mac QuickTime, and DivX-labeled AVI.
    "rm", "rmvb", "dv", "mod", "tod", "vob", "qt", "divx",
]
DEFAULT_EXTENSIONS = IMAGE_EXTENSIONS + VIDEO_EXTENSIONS

IMAGE_SUFFIXES = {f".{ext}" for ext in IMAGE_EXTENSIONS}
VIDEO_SUFFIXES = {f".{ext}" for ext in VIDEO_EXTENSIONS}
MEDIA_SUFFIXES = IMAGE_SUFFIXES | VIDEO_SUFFIXES

# Prefixes phones/cameras give generic, uninformative filenames -- worth
# folding a subject slug into those specifically (see build_filename).
GENERIC_FILENAME_PREFIXES = ("img_", "vid_", "mov_")


def sanitize_filename(name: str) -> str:
    name = re.sub(r"[^\w.\- ]+", "_", name)
    return name[:200] or "attachment"


def slugify(text: str, max_len: int = 40) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip()).strip("-").lower()
    return text[:max_len].strip("-")


def build_filename(original_name: str, dt, subject: str) -> str:
    """Prefix with the email's date so files sort chronologically; for
    generic camera/phone names like IMG_1234.JPG or VID_20210101.mp4,
    also fold in a subject slug since the original name carries no
    useful context on its own."""
    stem, suffix = Path(original_name).stem, Path(original_name).suffix
    date_prefix = dt.strftime("%Y-%m-%d") if dt else "unknown-date"
    segments = [date_prefix]
    if stem.lower().startswith(GENERIC_FILENAME_PREFIXES):
        subject_slug = slugify(subject or "")
        if subject_slug:
            segments.append(subject_slug)
    segments.append(stem)
    return "_".join(segments) + suffix


def build_query(extensions, start_date, end_date, extra_query):
    ext_clause = " OR ".join(f"filename:{ext}" for ext in extensions)
    parts = [f"has:attachment ({ext_clause})"]
    if start_date:
        parts.append(f"after:{start_date.strftime('%Y/%m/%d')}")
    if end_date:
        # Gmail's before: excludes the given day itself, so bump by one to
        # make end_date inclusive at the day level (exact time is enforced
        # separately via each message's internalDate).
        parts.append(f"before:{(end_date + timedelta(days=1)).strftime('%Y/%m/%d')}")
    if extra_query:
        parts.append(extra_query)
    return " ".join(parts)


def _walk_parts(payload):
    parts = []

    def walk(part):
        body = part.get("body", {})
        if part.get("filename") and "attachmentId" in body:
            parts.append(part)
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload)
    return parts


def _header(payload, name):
    for h in payload.get("headers", []):
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def run_download(
    service,
    output_dir: Path,
    state_path: Path,
    extensions=None,
    start_datetime=None,
    end_datetime=None,
    extra_query=None,
    dry_run=False,
    log=print,
):
    extensions = extensions or DEFAULT_EXTENSIONS
    output_dir.mkdir(parents=True, exist_ok=True)
    state = DownloadState(state_path)

    query = build_query(
        extensions,
        start_datetime.date() if start_datetime else None,
        end_datetime.date() if end_datetime else None,
        extra_query,
    )
    log(f"Gmail query: {query}")

    start_ms = int(start_datetime.timestamp() * 1000) if start_datetime else None
    end_ms = int(end_datetime.timestamp() * 1000) if end_datetime else None

    saved = skipped_seen = skipped_dupe = skipped_time = 0

    for msg_id in iter_message_ids(service, query):
        if state.has_processed(msg_id):
            skipped_seen += 1
            continue

        msg = get_message(service, msg_id)
        internal_ms = int(msg.get("internalDate", 0))
        if (start_ms and internal_ms < start_ms) or (end_ms and internal_ms > end_ms):
            skipped_time += 1
            state.mark_message_processed(msg_id)
            continue

        payload = msg.get("payload", {})
        subject = _header(payload, "Subject")
        sender = _header(payload, "From")
        date_header = _header(payload, "Date")
        internal_dt = datetime.fromtimestamp(internal_ms / 1000) if internal_ms else None

        for part in _walk_parts(payload):
            attachment_id = part["body"]["attachmentId"]
            data = get_attachment_bytes(service, msg_id, attachment_id)
            digest = hashlib.sha256(data).hexdigest()
            if state.has_content(digest):
                skipped_dupe += 1
                continue

            original_name = sanitize_filename(part.get("filename", "attachment.bin"))
            filename = build_filename(original_name, internal_dt, subject)
            target_dir = year_month_dir(output_dir, internal_dt)
            if not dry_run:
                target_dir.mkdir(parents=True, exist_ok=True)
            out_path = unique_path(target_dir, filename)
            if dry_run:
                log(f"Would save {out_path}")
            else:
                out_path.write_bytes(data)
                out_path = convert_to_mp4(out_path, log=log)
                state.record_content_hash(digest, str(out_path))
                state.record_saved_file(
                    msg_id, subject, sender, date_header, internal_ms, str(out_path)
                )
                log(f"Saved {out_path}")
            saved += 1

        state.mark_message_processed(msg_id)
        if not dry_run:
            state.save()

    verb = "Would save" if dry_run else "Saved"
    log(
        f"Done. {verb} {saved} new file(s); skipped {skipped_seen} already-processed "
        f"message(s), {skipped_dupe} duplicate attachment(s), {skipped_time} "
        "out-of-range message(s)."
    )
    return saved
