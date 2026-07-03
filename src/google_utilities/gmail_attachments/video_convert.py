"""Convert video formats that macOS/browsers can't play natively to
MP4/H.264+AAC via ffmpeg -- either right after each download, or as a
one-off batch pass over files downloaded before this existed."""
import shutil
import subprocess
from pathlib import Path

from .fsutil import unique_path

# Formats that don't play in an HTML5 <video> tag (Safari/Chrome) even
# though the file itself is fine -- WMV, general AVI-family codecs, plain
# MPEG-1/2, and the various pre-smartphone digicam/camcorder formats
# (RealMedia, raw DV, JVC/Panasonic camcorder dumps, DVD-Video streams,
# older QuickTime, DivX-labeled AVI).
CONVERTIBLE_SUFFIXES = {
    ".wmv", ".avi", ".mpg", ".mpeg",
    ".rm", ".rmvb", ".dv", ".mod", ".tod", ".vob", ".qt", ".divx",
}

_warned_missing_ffmpeg = False


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def convert_to_mp4(src: Path, dry_run=False, log=print) -> Path:
    """Convert src to an .mp4 alongside it. Returns the resulting path --
    the new .mp4 on success, or src unchanged if it's not a convertible
    format, ffmpeg isn't installed, or conversion fails."""
    global _warned_missing_ffmpeg

    if src.suffix.lower() not in CONVERTIBLE_SUFFIXES:
        return src

    if not ffmpeg_available():
        if not _warned_missing_ffmpeg:
            log(
                "ffmpeg not found -- leaving browser-incompatible video files "
                "unconverted (install with `brew install ffmpeg` to enable this)."
            )
            _warned_missing_ffmpeg = True
        return src

    target = unique_path(src.parent, src.stem + ".mp4")

    if dry_run:
        log(f"Would convert {src.name} -> {target.name}")
        return target

    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(src),
                "-c:v", "libx264", "-c:a", "aac",
                "-loglevel", "error",
                str(target),
            ],
            check=True,
        )
    except (subprocess.CalledProcessError, OSError) as e:
        log(f"ffmpeg conversion failed for {src.name}: {e} -- keeping original.")
        target.unlink(missing_ok=True)
        return src

    src.unlink()
    log(f"Converted {src.name} -> {target.name}")
    return target


def run_convert_videos(output_dir: Path, state_path: Path, dry_run=False, log=print):
    """Batch-convert any already-downloaded browser-incompatible video
    files (see CONVERTIBLE_SUFFIXES) sitting under output_dir, updating
    the state file's recorded paths to match."""
    from .state import DownloadState

    output_dir = output_dir.resolve()
    state = DownloadState(state_path) if state_path.exists() else None

    old_to_new = {}
    converted = 0

    for p in sorted(output_dir.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in CONVERTIBLE_SUFFIXES:
            continue
        result = convert_to_mp4(p, dry_run=dry_run, log=log)
        if result != p:
            old_to_new[str(p)] = str(result)
            converted += 1

    if state and not dry_run and old_to_new:
        for info in state.messages.values():
            info["saved_files"] = [old_to_new.get(f, f) for f in info.get("saved_files", [])]
        for digest, path in state.content_hashes.items():
            if path in old_to_new:
                state.content_hashes[digest] = old_to_new[path]
        state.save()
        log("State file updated with new paths.")

    verb = "Would convert" if dry_run else "Converted"
    log(f"Done. {verb} {converted} file(s).")
    return converted
