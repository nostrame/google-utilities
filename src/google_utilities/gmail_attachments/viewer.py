"""Minimal read-only Flask gallery for reviewing downloaded Gmail
attachments. Kept separate from the downloader: point it at the same
output directory and refresh the page to see new files as they land.

Photos are grouped by year/month and ordered oldest-to-newest, using each
message's actual send date from the state file when available (falling
back to file mtime for anything saved outside this tool, e.g. manually
copied in)."""
import calendar
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from flask import Flask, abort, render_template_string, request, send_from_directory

from .downloader import IMAGE_SUFFIXES, MEDIA_SUFFIXES, VIDEO_SUFFIXES
from .state import DownloadState

PAGE_TEMPLATE = """
<!doctype html>
<html>
<head>
  <title>{{ title }} -- {{ count }} item(s)</title>
  <style>
    body { font-family: sans-serif; background: #111; color: #eee; margin: 1.5rem; }
    h1 { font-size: 1.1rem; font-weight: normal; color: #999; }
    h2 { font-size: 1rem; color: #ccc; border-bottom: 1px solid #333; padding-bottom: 0.3rem;
         margin-top: 2rem; position: sticky; top: 2.5rem; background: #111; }
    #jump-bar { position: sticky; top: 0; background: #111; padding: 0.5rem 0; z-index: 5;
        display: flex; align-items: center; gap: 0.4rem; flex-wrap: wrap; }
    #jump-bar select { background: #222; color: #eee; border: 1px solid #444; border-radius: 4px;
        padding: 0.3rem 0.5rem; font-size: 0.85rem; margin-right: 1rem; }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px; }
    .grid a { display: block; cursor: pointer; position: relative; }
    .grid img, .grid video { width: 100%; height: 200px; object-fit: cover; border-radius: 4px; }
    .grid .video-badge { position: absolute; top: 6px; right: 6px; background: rgba(0,0,0,0.7);
        color: #fff; font-size: 0.7rem; padding: 0.1rem 0.4rem; border-radius: 3px; }
    .name { font-size: 0.7rem; color: #999; word-break: break-all; }

    #lightbox { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.92);
                z-index: 10; align-items: center; justify-content: center; flex-direction: column; }
    #lightbox img, #lightbox video { max-width: 92vw; max-height: 82vh; object-fit: contain; }
    #lightbox .caption { color: #ccc; margin-top: 0.75rem; font-size: 0.85rem; }
    #lightbox .close, #lightbox .nav { position: absolute; background: none; border: none;
        color: #eee; font-size: 2rem; cursor: pointer; padding: 1rem; }
    #lightbox .close { top: 0; right: 0; }
    #lightbox .prev { left: 0; top: 50%; transform: translateY(-50%); }
    #lightbox .next { right: 0; top: 50%; transform: translateY(-50%); }

    #top-link { position: fixed; bottom: 1.5rem; right: 1.5rem; background: #222; color: #eee;
        border: 1px solid #444; border-radius: 20px; padding: 0.5rem 1rem; font-size: 0.85rem;
        text-decoration: none; z-index: 20; }
    #top-link:hover { background: #333; }
  </style>
</head>
<body>
  <h1>{{ directory }} -- {{ count }} item(s), oldest to newest -- click to browse full size</h1>

  <a id="top-link" href="#" onclick="window.scrollTo({top: 0, behavior: 'smooth'}); return false;">&uarr; Top</a>

  <div id="jump-bar">
    <label for="media-filter">Show:</label>
    <select id="media-filter" onchange="setQueryParam('filter', this.value)">
      <option value="all" {% if media_filter == 'all' %}selected{% endif %}>All attachments</option>
      <option value="photos" {% if media_filter == 'photos' %}selected{% endif %}>Photos only</option>
      <option value="videos" {% if media_filter == 'videos' %}selected{% endif %}>Videos only</option>
    </select>

    <label for="refresh-interval">Auto-refresh:</label>
    <select id="refresh-interval" onchange="setQueryParam('refresh', this.value)">
      <option value="0" {% if refresh_seconds == 0 %}selected{% endif %}>Off</option>
      <option value="5" {% if refresh_seconds == 5 %}selected{% endif %}>Every 5s</option>
      <option value="30" {% if refresh_seconds == 30 %}selected{% endif %}>Every 30s</option>
      <option value="60" {% if refresh_seconds == 60 %}selected{% endif %}>Every 1 min</option>
    </select>

    <label for="jump">Jump to:</label>
    <select id="jump" onchange="if (this.value) { document.getElementById(this.value).scrollIntoView({behavior: 'smooth', block: 'start'}); }">
      <option value="">-- month --</option>
      {% for year, months in groups %}
        {% for month_num, month_name, filenames in months %}
        <option value="m-{{ year }}-{{ '%02d' % month_num }}">{{ month_name }} {{ year }}</option>
        {% endfor %}
      {% endfor %}
    </select>
  </div>

  {% for year, months in groups %}
    {% for month_num, month_name, filenames in months %}
      <h2 id="m-{{ year }}-{{ '%02d' % month_num }}">{{ month_name }} {{ year }}</h2>
      <div class="grid">
        {% for name in filenames %}
        <a onclick="openLightbox({{ index_map[name] }})">
          {% if is_video_map[name] %}
          <video muted preload="metadata"><source src="/file/{{ name }}"></video>
          <span class="video-badge">&#9654; video</span>
          {% else %}
          <img src="/file/{{ name }}" loading="lazy">
          {% endif %}
          <div class="name">{{ name.split('/')[-1] }}</div>
        </a>
        {% endfor %}
      </div>
    {% endfor %}
  {% endfor %}

  <div id="lightbox">
    <button class="close" onclick="closeLightbox()">&times;</button>
    <button class="nav prev" onclick="stepLightbox(-1)">&#8249;</button>
    <img id="lightbox-img">
    <video id="lightbox-video" controls style="display: none;"></video>
    <button class="nav next" onclick="stepLightbox(1)">&#8250;</button>
    <div class="caption" id="lightbox-caption"></div>
  </div>

  <script>
    const photos = {{ all_filenames | tojson }};
    const photoDates = {{ all_dates | tojson }};
    const isVideoFlags = {{ all_is_video | tojson }};
    const refreshSeconds = {{ refresh_seconds }};
    let currentIndex = null;
    let refreshTimer = null;

    function setQueryParam(key, value) {
      const url = new URL(window.location.href);
      url.searchParams.set(key, value);
      window.location.href = url.toString();
    }

    function scheduleRefresh() {
      clearTimeout(refreshTimer);
      if (refreshSeconds > 0) {
        refreshTimer = setTimeout(() => location.reload(), refreshSeconds * 1000);
      }
    }

    function openLightbox(index) {
      currentIndex = index;
      renderLightbox();
      document.getElementById('lightbox').style.display = 'flex';
      clearTimeout(refreshTimer);
    }

    function closeLightbox() {
      document.getElementById('lightbox').style.display = 'none';
      const videoEl = document.getElementById('lightbox-video');
      videoEl.pause();
      videoEl.removeAttribute('src');
      currentIndex = null;
      scheduleRefresh();
    }

    function stepLightbox(delta) {
      const next = currentIndex + delta;
      if (next >= 0 && next < photos.length) {
        currentIndex = next;
        renderLightbox();
      }
    }

    function fileUrl(relPath) {
      // Encode each path segment separately so literal "/" separators
      // between year/month folders survive (encodeURIComponent would
      // otherwise escape them to %2F and break routing).
      return '/file/' + relPath.split('/').map(encodeURIComponent).join('/');
    }

    function renderLightbox() {
      const name = photos[currentIndex];
      const imgEl = document.getElementById('lightbox-img');
      const videoEl = document.getElementById('lightbox-video');

      if (isVideoFlags[currentIndex]) {
        imgEl.style.display = 'none';
        imgEl.removeAttribute('src');
        videoEl.style.display = 'block';
        videoEl.src = fileUrl(name);
      } else {
        videoEl.pause();
        videoEl.removeAttribute('src');
        videoEl.style.display = 'none';
        imgEl.style.display = 'block';
        imgEl.src = fileUrl(name);
      }

      document.getElementById('lightbox-caption').textContent =
        photoDates[currentIndex] + '  --  ' + name.split('/').pop() +
        '  (' + (currentIndex + 1) + ' / ' + photos.length + ')';
    }

    document.addEventListener('keydown', (e) => {
      if (document.getElementById('lightbox').style.display !== 'flex') return;
      if (e.key === 'ArrowRight') stepLightbox(1);
      else if (e.key === 'ArrowLeft') stepLightbox(-1);
      else if (e.key === 'Escape') closeLightbox();
    });

    document.getElementById('lightbox').addEventListener('click', (e) => {
      if (e.target.id === 'lightbox') closeLightbox();
    });

    scheduleRefresh();
  </script>
</body>
</html>
"""


def _photo_dates(directory: Path):
    """Best-effort relative-path -> datetime for every photo/video under
    directory (searched recursively, since downloads now live in
    year/month subfolders)."""
    state_path = directory / ".gmail_attachments_state.json"
    known_ms = DownloadState(state_path).file_dates() if state_path.exists() else {}

    dates = {}
    for p in directory.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in MEDIA_SUFFIXES:
            continue
        rel = str(p.relative_to(directory))
        ms = known_ms.get(p.name)
        dates[rel] = datetime.fromtimestamp(ms / 1000) if ms else datetime.fromtimestamp(p.stat().st_mtime)
    return dates


def _grouped_by_year_month(dates: dict):
    """Returns [(year, [(month_num, month_name, [filenames sorted oldest-first]), ...]), ...],
    itself ordered oldest year/month first."""
    buckets = defaultdict(list)
    for name, dt in dates.items():
        buckets[(dt.year, dt.month)].append((dt, name))

    groups = defaultdict(list)
    for (year, month), entries in sorted(buckets.items()):
        entries.sort(key=lambda pair: pair[0])
        filenames = [name for _, name in entries]
        groups[year].append((month, calendar.month_name[month], filenames))

    return sorted(groups.items())


def create_app(directory: Path, title: str = "Gmail Attachments") -> Flask:
    directory = directory.resolve()
    app = Flask(__name__)

    @app.get("/")
    def index():
        media_filter = request.args.get("filter", "all")
        if media_filter not in ("all", "photos", "videos"):
            media_filter = "all"

        try:
            refresh_seconds = int(request.args.get("refresh", 0))
        except ValueError:
            refresh_seconds = 0
        if refresh_seconds not in (0, 5, 30, 60):
            refresh_seconds = 0

        dates = _photo_dates(directory)
        if media_filter == "photos":
            dates = {n: dt for n, dt in dates.items() if Path(n).suffix.lower() in IMAGE_SUFFIXES}
        elif media_filter == "videos":
            dates = {n: dt for n, dt in dates.items() if Path(n).suffix.lower() in VIDEO_SUFFIXES}

        groups = _grouped_by_year_month(dates)
        all_filenames = [
            name for _, months in groups for _, _, names in months for name in names
        ]
        all_dates = [dates[name].strftime("%B %-d, %Y") for name in all_filenames]
        index_map = {name: i for i, name in enumerate(all_filenames)}
        is_video_map = {name: Path(name).suffix.lower() in VIDEO_SUFFIXES for name in all_filenames}
        all_is_video = [is_video_map[name] for name in all_filenames]
        return render_template_string(
            PAGE_TEMPLATE,
            title=title,
            directory=str(directory),
            count=len(dates),
            groups=groups,
            all_filenames=all_filenames,
            all_dates=all_dates,
            index_map=index_map,
            is_video_map=is_video_map,
            all_is_video=all_is_video,
            media_filter=media_filter,
            refresh_seconds=refresh_seconds,
        )

    @app.get("/file/<path:filename>")
    def file(filename):
        if Path(filename).suffix.lower() not in MEDIA_SUFFIXES:
            abort(404)
        # send_from_directory rejects any path that escapes `directory`.
        return send_from_directory(directory, filename)

    return app


def run_viewer(directory: Path, host="127.0.0.1", port=5000, title: str = "Gmail Attachments"):
    create_app(Path(directory), title=title).run(host=host, port=port)
