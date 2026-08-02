import os
import json
import subprocess
from pathlib import Path

class DownloadVerificationError(Exception):
    pass

def verify_downloaded_media(path: str) -> dict:
    file_path = Path(path)

    if not file_path.exists():
        raise DownloadVerificationError("OUTPUT_FILE_NOT_FOUND")

    if not file_path.is_file():
        raise DownloadVerificationError("OUTPUT_PATH_NOT_FILE")

    # Rejects tiny files (under 100KB)
    if file_path.stat().st_size < 100_000:
        raise DownloadVerificationError("OUTPUT_FILE_TOO_SMALL")

    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_streams",
        "-show_format",
        "-of",
        "json",
        str(file_path),
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise DownloadVerificationError("FFPROBE_TIMEOUT") from exc
    except subprocess.CalledProcessError as exc:
        # If it's not a valid media file or ffprobe is not installed
        raise DownloadVerificationError("FFPROBE_FAILED") from exc
    except FileNotFoundError as exc:
        # If ffprobe is not installed in the environment (e.g. CI or local without ffprobe)
        # We can raise FFPROBE_FAILED to be safe as per requirements, but let's raise it.
        raise DownloadVerificationError("FFPROBE_FAILED") from exc

    try:
        metadata = json.loads(result.stdout)
    except Exception as exc:
        raise DownloadVerificationError("FFPROBE_FAILED") from exc

    streams = metadata.get("streams", [])
    video_streams = [
        stream
        for stream in streams
        if stream.get("codec_type") == "video"
    ]

    if not video_streams:
        raise DownloadVerificationError("VIDEO_STREAM_MISSING")

    duration_raw = metadata.get("format", {}).get("duration")

    try:
        duration = float(duration_raw)
    except (TypeError, ValueError):
        raise DownloadVerificationError("INVALID_VIDEO_DURATION")

    if duration <= 0:
        raise DownloadVerificationError("INVALID_VIDEO_DURATION")

    return metadata
