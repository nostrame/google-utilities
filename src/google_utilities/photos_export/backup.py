"""Syncs --output-dir's extracted photos/videos to S3, then -- only if
--delete-after-sync -- deletes local files once (and only once) confirmed
present in S3.

Confirmation comes solely from parsing `aws s3 sync`'s own per-file
`upload: <local> to <s3-uri>` success lines, which the CLI's result layer
only emits after a transfer actually completes -- never inferred from the
whole process's exit code, since a partial-failure run (exit 1) can still
have successfully uploaded most files. `--delete` is never passed to
`aws s3 sync`: an object already in S3 is never removed just because a
local file vanished. Never pass `--quiet` or `--only-show-errors` either --
both suppress the `upload:` lines this whole design depends on.

Known limitation: a file already synced by hand before this tool existed
won't generate a fresh `upload:` line, so it won't be recognized as
confirmed and won't be auto-deleted -- it just sits there harmlessly. Not
a safety issue, just a smaller cleanup scope than a full bucket-listing
cross-check would give.

Designed to run safely alongside `watch` writing new files into the same
directory tree concurrently, with no locking: every deletion is gated on a
(size, mtime) fingerprint re-checked immediately before unlinking, not
just on "this path was confirmed at some point" -- because a deleted
photo's filename can later be reused by unrelated content. extractor.py's
unique_path() only avoids collisions against files currently on disk, so
once this module starts deleting extracted photos (nothing else in this
codebase ever has before), a freed name becomes fair game for a later,
unrelated file to land at that same path.

`run_s3_sync_watch` periodically (--audit-interval) cross-checks that S3's
actual object count is keeping pace with BackupState.total_confirmed -- an
ever-incrementing counter separate from confirmed_synced, which is only a
working set of "confirmed but not yet deleted" files and empties out
almost immediately with --delete-after-sync on, so it can't answer "how
many have we ever confirmed" on its own.
"""
import json
import subprocess
import time
from pathlib import Path

STATE_FILENAME = ".google_photos_backup_state.json"

_UPLOAD_PREFIX = "upload: "
_DRYRUN_PREFIX = "(dryrun) "
_S3_SEPARATOR = " to s3://"


class BackupState:
    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text()) if path.exists() else {}
        # rel_path -> {"size": int, "mtime": float}
        self.confirmed_synced = data.get("confirmed_synced", {})
        # Ever-incrementing, never decremented even once an entry above is
        # deleted+forgotten -- confirmed_synced is a working set of
        # "confirmed but not yet deleted" files that empties out almost
        # immediately with --delete-after-sync on, so it can't answer "how
        # many have we EVER confirmed"; this counter can, which is what the
        # periodic S3-object-count audit (see audit_backup_progress) needs.
        self.total_confirmed = data.get("total_confirmed", 0)

    def has_confirmed(self, rel_path: str) -> bool:
        return rel_path in self.confirmed_synced

    def mark_confirmed(self, rel_path: str, size, mtime) -> None:
        self.confirmed_synced[rel_path] = {"size": size, "mtime": mtime}
        self.total_confirmed += 1

    def fingerprint(self, rel_path: str):
        return self.confirmed_synced.get(rel_path)

    def forget(self, rel_path: str) -> None:
        self.confirmed_synced.pop(rel_path, None)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {"confirmed_synced": self.confirmed_synced, "total_confirmed": self.total_confirmed},
                indent=2,
            )
        )


def _parse_uploaded_paths(stdout: str):
    """Local path string from every 'upload: <local> to s3://...' line in
    aws s3 sync's stdout -- printed only after a transfer's SuccessResult,
    never before. Splits on the LAST ' to s3://' rather than the first
    ' to ' so a local filename that happens to contain literal ' to '
    (e.g. "note to self.jpg") isn't truncated wrong -- an s3:// URI is the
    only thing on the line guaranteed to start with that scheme."""
    paths = []
    for line in stdout.splitlines():
        line = line.rstrip("\r")
        if line.startswith(_DRYRUN_PREFIX):
            line = line[len(_DRYRUN_PREFIX):]
        if not line.startswith(_UPLOAD_PREFIX):
            continue
        rest = line[len(_UPLOAD_PREFIX):]
        if _S3_SEPARATOR not in rest:
            continue
        local_str, _, _s3_key = rest.rpartition(_S3_SEPARATOR)
        paths.append(local_str)
    return paths


def format_backup_report(local_dir: Path, s3_uri: str, state: BackupState, delete_after_sync: bool) -> str:
    lines = [f"☁️  S3 backup — {local_dir} → {s3_uri}", "─" * 60]
    lines.append(f"📦 Pending deletion (confirmed, not yet removed): {len(state.confirmed_synced)} file(s)")
    lines.append(f"📈 Confirmed uploaded, all-time: {state.total_confirmed} file(s)")
    lines.append(f"🗑️  Delete after sync: {'on' if delete_after_sync else 'off (pass --delete-after-sync to enable)'}")
    lines.append("─" * 60)
    return "\n".join(lines)


def _cleanup_empty_dirs(dirs, local_dir: Path, log) -> None:
    """Best-effort tidy-up of now-possibly-empty month (and year) folders
    after deletions. rmdir() itself is the safety mechanism, not a
    pre-check: it atomically refuses to remove a non-empty directory, so
    if `watch` writes a new file into one of these dirs in the same
    instant, the rmdir() call simply fails harmlessly -- no separate
    "is it empty" check-then-act race is needed."""
    seen = set()
    for month_dir in dirs:
        if month_dir in seen or month_dir == local_dir:
            continue
        seen.add(month_dir)
        try:
            month_dir.rmdir()
            log(f"🧹 Removed empty {month_dir}")
        except OSError:
            continue
        year_dir = month_dir.parent
        if year_dir == local_dir:
            continue
        try:
            year_dir.rmdir()
            log(f"🧹 Removed empty {year_dir}")
        except OSError:
            pass


def count_remote_objects(s3_uri: str, log=print):
    """Total object count currently under s3_uri, via `aws s3 ls --recursive`
    (one line per object; the CLI paginates internally, so this reflects the
    full prefix regardless of size). Returns None if the listing fails."""
    cmd = ["aws", "s3", "ls", s3_uri, "--recursive"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:
        log("aws CLI not found on PATH -- can't audit S3 object count.")
        return None
    if result.returncode != 0:
        log(f"⚠️  Couldn't list {s3_uri} for the audit check (exit {result.returncode}): {result.stderr.strip()}")
        return None
    return len(result.stdout.splitlines())


def audit_backup_progress(s3_uri: str, state: BackupState, log=print):
    """Sanity-checks that S3's actual object count is keeping pace with how
    many files this tool has ever confirmed uploading. S3 having MORE
    objects than our own total is healthy and expected (pre-existing files
    from manual syncs before this tool existed, per the module's documented
    limitation); S3 having FEWER is the interesting case -- it means some
    upload we believe succeeded may not actually be sitting in the bucket
    (or something external removed objects), worth a closer look."""
    remote_count = count_remote_objects(s3_uri, log=log)
    if remote_count is None:
        return
    if remote_count >= state.total_confirmed:
        log(
            f"🔍 Audit: confirmed {state.total_confirmed} upload(s) total via this tool; "
            f"S3 has {remote_count} object(s) under this prefix. ✅ Keeping pace."
        )
    else:
        log(
            f"🔍 Audit: confirmed {state.total_confirmed} upload(s) total via this tool, but "
            f"S3 only has {remote_count} object(s) under this prefix -- that's fewer than "
            "we've confirmed uploading. ⚠️  Worth checking whether something's off (a failed "
            "upload we mis-recorded, or objects removed from the bucket by something else)."
        )


def run_s3_sync_cycle(
    local_dir: Path,
    s3_uri: str,
    state_path: Path,
    delete_after_sync=False,
    dry_run=False,
    log=print,
):
    """One pass: `aws s3 sync <local_dir> <s3_uri>` (never --delete), parse
    stdout for confirmed uploads, record them, then -- only if
    delete_after_sync and not dry_run -- delete local files confirmed
    synced (this run or a previous one) whose current (size, mtime) still
    matches the fingerprint recorded at confirmation time.

    Returns (uploaded_count, deleted_count).
    """
    local_dir = Path(local_dir)
    if not local_dir.exists():
        log(f"⏸️  {local_dir} doesn't exist (unmounted drive?) -- nothing to sync.")
        return 0, 0

    state = BackupState(state_path)
    log(format_backup_report(local_dir, s3_uri, state, delete_after_sync))

    cmd = [
        "aws", "s3", "sync", str(local_dir), s3_uri,
        "--no-progress",
        "--exclude", ".google_photos_*",
        "--exclude", "*.tmp",
        "--exclude", ".DS_Store",
    ]
    if dry_run:
        cmd.append("--dryrun")

    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:
        log("aws CLI not found on PATH -- install/configure the AWS CLI before running backup.")
        return 0, 0

    if result.returncode not in (0, 1):
        log(f"aws s3 sync failed to run (exit {result.returncode}): {result.stderr.strip()}")
        return 0, 0

    uploaded_paths = _parse_uploaded_paths(result.stdout)
    if result.returncode == 1:
        log(
            f"⚠️  aws s3 sync reported errors on some file(s) (exit 1): "
            f"{result.stderr.strip()[:2000]}. Still recording the {len(uploaded_paths)} "
            "file(s) it confirmed uploaded this run; anything it failed on wasn't "
            "printed as 'upload:' and will be retried next cycle."
        )

    if dry_run:
        log(f"Would upload {len(uploaded_paths)} file(s) this cycle (--dry-run: nothing recorded or deleted).")
        return len(uploaded_paths), 0

    resolved_local_dir = local_dir.resolve()
    uploaded = 0
    for local_str in uploaded_paths:
        abs_path = Path(local_str).resolve()
        try:
            rel_path = abs_path.relative_to(resolved_local_dir)
        except ValueError:
            log(f"⚠️  Skipping upload path outside {local_dir}: {local_str}")
            continue
        key = rel_path.as_posix()
        try:
            st = abs_path.stat()
        except FileNotFoundError:
            log(f"⚠️  {abs_path} confirmed uploaded but vanished before it could be fingerprinted.")
            continue
        state.mark_confirmed(key, size=st.st_size, mtime=st.st_mtime)
        uploaded += 1
        log(f"📤 Confirmed synced: {rel_path}")

    if uploaded:
        state.save()

    deleted = 0
    if delete_after_sync:
        touched_dirs = set()
        for rel_path_str in sorted(state.confirmed_synced):
            abs_path = local_dir / rel_path_str
            fp = state.confirmed_synced[rel_path_str]
            if not abs_path.exists():
                state.forget(rel_path_str)
                continue
            st = abs_path.stat()
            if st.st_size != fp["size"] or st.st_mtime != fp["mtime"]:
                log(f"⏭️  Not deleting {abs_path}: changed since being confirmed synced -- will be re-synced.")
                continue
            abs_path.unlink()
            state.forget(rel_path_str)
            touched_dirs.add(abs_path.parent)
            deleted += 1
            log(f"🗑️  Deleted {abs_path} (confirmed in S3).")

        if deleted:
            state.save()
        _cleanup_empty_dirs(touched_dirs, local_dir, log)

    summary = f"Uploaded {uploaded} new file(s)"
    if delete_after_sync:
        summary += f"; deleted {deleted} confirmed-synced local file(s)"
    log(f"Done. {summary}.")
    return uploaded, deleted


def run_s3_sync_watch(
    local_dir: Path,
    s3_uri: str,
    state_path: Path,
    delete_after_sync=False,
    poll_interval=60,
    audit_interval=300,
    log=print,
):
    local_dir = Path(local_dir)
    log(f"☁️  Watching {local_dir} to back up to {s3_uri}. Press Ctrl+C to stop.\n")
    last_audit = 0.0
    try:
        while True:
            uploaded, deleted = run_s3_sync_cycle(
                local_dir, s3_uri, state_path,
                delete_after_sync=delete_after_sync, log=log,
            )

            if audit_interval and time.time() - last_audit >= audit_interval:
                audit_backup_progress(s3_uri, BackupState(state_path), log=log)
                last_audit = time.time()

            if uploaded > 0 or deleted > 0:
                log("🔁 Made progress -- checking again right away.\n")
                continue
            log(f"⏱️  Nothing new to sync -- checking again in {poll_interval}s.\n")
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        log("\n🛑 Stopped backing up.")
