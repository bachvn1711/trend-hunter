"""
tools/download_history.py
-------------------------
Persistent download-history helpers.

Uses the existing SQLite database (via db_manager) so history survives
across process restarts.  No in-memory-only state is kept here.
"""

import logging
from typing import Optional

logger = logging.getLogger("trend_hunter.download_history")


def is_already_downloaded(canonical_url: str, video_id: Optional[str] = None) -> bool:
    """
    Returns True if a video with the given canonical_url **or** video_id has
    already been fully downloaded (status = 'fully_processed') in the DB.
    """
    from database.db_manager import get_downloaded_urls, get_downloaded_video_ids

    try:
        downloaded_urls = get_downloaded_urls()
        if canonical_url and canonical_url in downloaded_urls:
            logger.debug(f"[HISTORY] canonical_url already downloaded: {canonical_url}")
            return True

        if video_id:
            downloaded_ids = get_downloaded_video_ids()
            if video_id in downloaded_ids:
                logger.debug(f"[HISTORY] video_id already downloaded: {video_id}")
                return True
    except Exception as exc:
        logger.warning(f"[HISTORY] Could not query download history: {exc}")

    return False


def mark_downloaded(
    canonical_url: str,
    video_id: Optional[str],
    local_path: str,
    record=None,
) -> bool:
    """
    Persists the fully-downloaded status for a video.

    If *record* (a VideoRecord) is provided it is updated in-place and saved.
    Otherwise a minimal record is saved so history queries work on re-run.
    """
    from database.db_manager import save_video_record, get_video_by_url
    from database.models import VideoRecord

    try:
        # Prefer to update an existing record so we don't lose metadata
        existing = get_video_by_url(canonical_url)
        if existing is None and canonical_url:
            existing = get_video_by_url(canonical_url)

        if record is not None:
            record.canonical_url = canonical_url
            record.video_id = video_id
            record.local_path = local_path
            record.status = "fully_processed"
            return save_video_record(record)

        if existing is not None:
            existing.canonical_url = canonical_url
            existing.video_id = video_id
            existing.local_path = local_path
            existing.status = "fully_processed"
            return save_video_record(existing)

        # Fallback: create a minimal stub record
        stub = VideoRecord(
            platform="unknown",
            url=canonical_url,
            canonical_url=canonical_url,
            video_id=video_id,
            creator="unknown",
            title="",
            publish_time="",
            status="fully_processed",
            local_path=local_path,
        )
        return save_video_record(stub)

    except Exception as exc:
        logger.error(f"[HISTORY] Failed to mark as downloaded: {exc}")
        return False
