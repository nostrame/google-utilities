"""Web alternative to the interactive `cleanup` terminal prompt: a local
Flask app that shows each pending message grouped with its own
downloaded photos, so you can actually see what you're about to
archive/trash/delete instead of judging by filename alone. Permanent
delete is gated behind allow_permanent_delete and always requires
confirming a modal dialog before the request is even sent."""
from pathlib import Path

from flask import Flask, abort, redirect, render_template_string, request, send_from_directory, url_for

from .downloader import MEDIA_SUFFIXES, VIDEO_SUFFIXES
from .gmail_client import MessageNotFoundError, archive_message, delete_message, trash_message
from .state import DownloadState


def _human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


PAGE_TEMPLATE = """
<!doctype html>
<html>
<head>
  <title>Gmail Cleanup -- {{ remaining }} pending</title>
  <style>
    body { font-family: sans-serif; background: #111; color: #eee; margin: 1.5rem; max-width: 900px; }
    h1 { font-size: 1.1rem; font-weight: normal; color: #999; }
    .card { border: 1px solid #333; border-radius: 6px; padding: 1rem; margin-bottom: 1.5rem; }
    .subject { font-size: 1.05rem; margin-bottom: 0.2rem; }
    .meta { color: #999; font-size: 0.8rem; margin-bottom: 0.75rem; }
    .meta a { color: #7ab8ff; }
    .size { color: #ccc; font-weight: 600; }
    .photos { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 0.75rem; }
    .photos a img, .photos a video { max-width: 220px; max-height: 220px; border-radius: 4px; display: block; }
    .actions { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
    button { padding: 0.4rem 0.9rem; border-radius: 4px; border: 1px solid #444;
             background: #222; color: #eee; cursor: pointer; font-size: 0.85rem; }
    button:hover { background: #333; }
    button.danger { border-color: #833; }
    .empty { color: #999; }
    .controls { margin-bottom: 1rem; }
    .controls select { background: #222; color: #eee; border: 1px solid #444; border-radius: 4px;
        padding: 0.3rem 0.5rem; font-size: 0.85rem; }

    dialog { background: #1a1a1a; color: #eee; border: 1px solid #444; border-radius: 8px;
             padding: 1.5rem; max-width: 360px; }
    dialog::backdrop { background: rgba(0,0,0,0.7); }
    dialog p { margin-top: 0; }
    .dialog-actions { display: flex; justify-content: flex-end; gap: 0.5rem; }

    #top-link { position: fixed; bottom: 1.5rem; right: 1.5rem; background: #222; color: #eee;
        border: 1px solid #444; border-radius: 20px; padding: 0.5rem 1rem; font-size: 0.85rem;
        text-decoration: none; z-index: 20; }
    #top-link:hover { background: #333; }
  </style>
</head>
<body>
  <h1>{{ remaining }} email(s) awaiting a decision</h1>

  <a id="top-link" href="#" onclick="window.scrollTo({top: 0, behavior: 'smooth'}); return false;">&uarr; Top</a>

  <div class="controls">
    <label for="sort-select">Sort by:</label>
    <select id="sort-select" onchange="location.href = '/?sort=' + this.value">
      <option value="date" {% if sort == 'date' %}selected{% endif %}>Date (oldest first)</option>
      <option value="size" {% if sort == 'size' %}selected{% endif %}>Size (largest first)</option>
      <option value="from" {% if sort == 'from' %}selected{% endif %}>Sender (A-Z)</option>
    </select>
  </div>

  {% if not messages %}
  <p class="empty">Nothing to clean up -- no downloaded messages are awaiting a decision.</p>
  {% endif %}

  {% for m in messages %}
  <div class="card">
    <div class="subject">{{ m.subject }}</div>
    <div class="meta">
      {{ m.from }} &middot; {{ m.date }} &middot; <span class="size">{{ m.size }}</span>
      &middot; <a href="{{ m.gmail_url }}" target="_blank">Open in Gmail &#8599;</a>
    </div>
    <div class="photos">
      {% for f in m.files %}
      <a href="/file/{{ f.path }}" target="_blank">
        {% if f.is_video %}
        <video muted preload="metadata" controls><source src="/file/{{ f.path }}"></video>
        {% else %}
        <img src="/file/{{ f.path }}" loading="lazy">
        {% endif %}
      </a>
      {% endfor %}
    </div>
    <form method="post" action="/action/{{ m.msg_id }}" class="actions">
      <input type="hidden" name="sort" value="{{ sort }}">
      <button name="action" value="keep">Keep</button>
      <button name="action" value="archive">Archive</button>
      <button name="action" value="trash">Trash</button>
      {% if allow_permanent_delete %}
      <button type="button" class="danger" onclick="confirmDelete(this)">Delete permanently</button>
      {% endif %}
    </form>
  </div>
  {% endfor %}

  <dialog id="confirm-dialog">
    <p>Permanently delete this email? This cannot be undone.</p>
    <div class="dialog-actions">
      <button type="button" onclick="cancelDialog()">Cancel</button>
      <button type="button" class="danger" onclick="proceedDelete()">Yes, delete permanently</button>
    </div>
  </dialog>

  <script>
    let pendingForm = null;

    function confirmDelete(button) {
      pendingForm = button.closest('form');
      document.getElementById('confirm-dialog').showModal();
    }

    function cancelDialog() {
      document.getElementById('confirm-dialog').close();
      pendingForm = null;
    }

    function proceedDelete() {
      if (pendingForm) {
        let hidden = pendingForm.querySelector('input[name="action"][type="hidden"]');
        if (!hidden) {
          hidden = document.createElement('input');
          hidden.type = 'hidden';
          hidden.name = 'action';
          pendingForm.appendChild(hidden);
        }
        hidden.value = 'delete';
        pendingForm.requestSubmit();
      }
      document.getElementById('confirm-dialog').close();
    }
  </script>
</body>
</html>
"""


def create_cleanup_app(service, output_dir: Path, state_path: Path, allow_permanent_delete=False, dry_run=False, log=print) -> Flask:
    output_dir = output_dir.resolve()
    app = Flask(__name__)

    def _pending():
        state = DownloadState(state_path)
        return state, state.pending_cleanup_messages()

    @app.get("/")
    def index():
        sort = request.args.get("sort", "date")
        if sort not in ("date", "size", "from"):
            sort = "date"

        _, pending = _pending()
        messages = []
        for msg_id, info in pending.items():
            files = [Path(f) for f in info.get("saved_files", [])]
            total_size = sum(f.stat().st_size for f in files if f.exists())

            def rel(f):
                try:
                    return str(f.relative_to(output_dir))
                except ValueError:
                    return f.name

            messages.append(
                {
                    "msg_id": msg_id,
                    "subject": info.get("subject") or "(no subject)",
                    "from": info.get("from", ""),
                    "date": info.get("date", ""),
                    "internal_ms": info.get("internal_ms") or 0,
                    "size_bytes": total_size,
                    "size": _human_bytes(total_size),
                    "gmail_url": f"https://mail.google.com/mail/u/0/#all/{msg_id}",
                    "files": [
                        {"path": rel(f), "is_video": f.suffix.lower() in VIDEO_SUFFIXES}
                        for f in files
                    ],
                }
            )

        if sort == "size":
            messages.sort(key=lambda m: m["size_bytes"], reverse=True)
        elif sort == "from":
            messages.sort(key=lambda m: m["from"].lower())
        else:
            messages.sort(key=lambda m: m["internal_ms"])

        return render_template_string(
            PAGE_TEMPLATE,
            messages=messages,
            remaining=len(messages),
            allow_permanent_delete=allow_permanent_delete,
            sort=sort,
        )

    @app.get("/file/<path:filename>")
    def file(filename):
        if Path(filename).suffix.lower() not in MEDIA_SUFFIXES:
            abort(404)
        # send_from_directory rejects any path that escapes `output_dir`.
        return send_from_directory(output_dir, filename)

    @app.post("/action/<msg_id>")
    def action(msg_id):
        sort = request.form.get("sort", "date")
        redirect_target = redirect(url_for("index", sort=sort))

        state, pending = _pending()
        if msg_id not in pending:
            return redirect_target

        chosen = request.form.get("action")
        if chosen not in ("keep", "archive", "trash", "delete"):
            return redirect_target

        if chosen == "delete" and not allow_permanent_delete:
            log(f"Delete blocked for {msg_id}: --allow-permanent-delete not set.")
            return redirect_target

        if dry_run:
            log(f"Would {chosen}: {pending[msg_id].get('subject')}")
            return redirect_target

        try:
            if chosen == "archive":
                archive_message(service, msg_id)
            elif chosen == "trash":
                trash_message(service, msg_id)
            elif chosen == "delete":
                delete_message(service, msg_id)
        except MessageNotFoundError:
            log(f"{msg_id} is already gone from Gmail -- marking resolved.")
            state.record_cleanup_action(msg_id, "already-gone")
            state.save()
            return redirect_target

        state.record_cleanup_action(msg_id, chosen)
        state.save()
        log(f"{chosen}: {pending[msg_id].get('subject')}")
        return redirect_target

    return app


def run_web_cleanup(
    service,
    output_dir: Path,
    state_path: Path,
    allow_permanent_delete=False,
    dry_run=False,
    host="127.0.0.1",
    port=5001,
    log=print,
):
    create_cleanup_app(service, output_dir, state_path, allow_permanent_delete, dry_run, log).run(
        host=host, port=port
    )
