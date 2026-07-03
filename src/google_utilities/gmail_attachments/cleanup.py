"""Interactive review step: for each message whose attachments were
already downloaded, decide what to do with the source email. Runs after
`download` (and typically after reviewing photos with `view`), so bulk
exports stay unattended and mailbox changes only happen once you've
actually looked at what came down."""
import time

from .gmail_client import MessageNotFoundError, archive_message, delete_message, trash_message
from .state import DownloadState

ACTIONS = {"k": "keep", "a": "archive", "t": "trash", "d": "delete"}


def run_cleanup(
    service,
    state_path,
    allow_permanent_delete=False,
    dry_run=False,
    prompt=input,
    log=print,
):
    state = DownloadState(state_path)
    pending = state.pending_cleanup_messages()

    if not pending:
        log("Nothing to clean up -- no downloaded messages are awaiting a decision.")
        return

    counts = {"keep": 0, "archive": 0, "trash": 0, "delete": 0}

    for i, (msg_id, info) in enumerate(pending.items(), start=1):
        log(f"\n[{i}/{len(pending)}] {info.get('subject') or '(no subject)'}")
        log(f"  From: {info.get('from', '')}")
        log(f"  Date: {info.get('date', '')}")
        for f in info.get("saved_files", []):
            log(f"  Saved: {f}")

        choices = "k=keep, a=archive, t=trash" + (", d=DELETE permanently" if allow_permanent_delete else "")
        answer = prompt(f"  Action? [{choices}, q=quit] ").strip().lower()

        if answer == "q":
            break
        if answer not in ACTIONS or (answer == "d" and not allow_permanent_delete):
            log("  Not understood -- skipping for now, will ask again next run.")
            continue

        action = ACTIONS[answer]

        if action == "delete":
            confirm = prompt(
                f"  Type DELETE to permanently remove '{info.get('subject') or msg_id}' "
                "(cannot be undone): "
            )
            if confirm != "DELETE":
                log("  Not confirmed -- skipping for now, will ask again next run.")
                continue

        if dry_run:
            log(f"  Would {action}")
        else:
            try:
                if action == "archive":
                    archive_message(service, msg_id)
                elif action == "trash":
                    trash_message(service, msg_id)
                elif action == "delete":
                    delete_message(service, msg_id)
            except MessageNotFoundError:
                log("  Already gone from Gmail -- marking resolved.")
                state.record_cleanup_action(msg_id, "already-gone")
                state.save()
                counts[action] += 1
                continue
            state.record_cleanup_action(msg_id, action)
            state.save()

        counts[action] += 1

    log(
        f"\nDone. keep={counts['keep']} archive={counts['archive']} "
        f"trash={counts['trash']} delete={counts['delete']}"
    )


def run_auto_trash(service, state_path, dry_run=False, delay=0.3, log=print):
    """Trash every pending message without prompting. Pauses `delay`
    seconds between API calls (only when actually trashing, not on
    --dry-run) to stay well under Gmail's per-user rate limits when
    processing many messages back to back."""
    state = DownloadState(state_path)
    pending = state.pending_cleanup_messages()

    if not pending:
        log("Nothing to clean up -- no downloaded messages are awaiting a decision.")
        return 0

    trashed = 0
    for i, (msg_id, info) in enumerate(pending.items(), start=1):
        subject = info.get("subject") or "(no subject)"

        if dry_run:
            log(f"[{i}/{len(pending)}] Would trash: {subject}")
            trashed += 1
            continue

        try:
            trash_message(service, msg_id)
            state.record_cleanup_action(msg_id, "trash")
            log(f"[{i}/{len(pending)}] Trashed: {subject}")
        except MessageNotFoundError:
            state.record_cleanup_action(msg_id, "already-gone")
            log(f"[{i}/{len(pending)}] {subject}: already gone from Gmail -- marking resolved.")

        state.save()
        trashed += 1
        time.sleep(delay)

    verb = "Would trash" if dry_run else "Trashed"
    log(f"\nDone. {verb} {trashed} email(s).")
    return trashed
