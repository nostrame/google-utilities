"""Thin wrapper around the Gmail API: listing messages and fetching
attachments, with exponential backoff for rate-limit / transient errors."""
import base64
import random
import time

from googleapiclient.errors import HttpError

RETRYABLE_STATUS = {403, 429, 500, 502, 503}


class MessageNotFoundError(Exception):
    """The message no longer exists on Gmail's servers -- e.g. it was
    already deleted through some other path (webmail, another client,
    Trash auto-purge) and our local state just hadn't caught up."""


def _call_with_backoff(request, max_retries=6):
    for attempt in range(max_retries):
        try:
            return request.execute()
        except HttpError as e:
            status = getattr(e.resp, "status", None)
            if status == 404:
                raise MessageNotFoundError(str(e)) from e
            if status not in RETRYABLE_STATUS or attempt == max_retries - 1:
                raise
            time.sleep((2**attempt) + random.uniform(0, 1))


def iter_message_ids(service, query, page_size=500):
    page_token = None
    while True:
        resp = _call_with_backoff(
            service.users()
            .messages()
            .list(userId="me", q=query, pageToken=page_token, maxResults=page_size)
        )
        for m in resp.get("messages", []):
            yield m["id"]
        page_token = resp.get("nextPageToken")
        if not page_token:
            break


def get_message(service, msg_id):
    return _call_with_backoff(service.users().messages().get(userId="me", id=msg_id))


def get_attachment_bytes(service, msg_id, attachment_id):
    att = _call_with_backoff(
        service.users()
        .messages()
        .attachments()
        .get(userId="me", messageId=msg_id, id=attachment_id)
    )
    return base64.urlsafe_b64decode(att["data"].encode("utf-8"))


def archive_message(service, msg_id):
    """Remove the INBOX label; the message stays in All Mail/search, fully reversible."""
    _call_with_backoff(
        service.users().messages().modify(userId="me", id=msg_id, body={"removeLabelIds": ["INBOX"]})
    )


def trash_message(service, msg_id):
    """Move to Trash; Gmail auto-purges Trash after ~30 days, recoverable until then."""
    _call_with_backoff(service.users().messages().trash(userId="me", id=msg_id))


def delete_message(service, msg_id):
    """Permanently and immediately delete the message. Not recoverable."""
    _call_with_backoff(service.users().messages().delete(userId="me", id=msg_id))
