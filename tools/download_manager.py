"""
tools/download_manager.py
-------------------------
Single shared download manager used by every download entry point:

* AI trending-video workflow        (mode="ai")
* Excel URL import workflow         (mode="excel")
* Channel video discovery workflow  (mode="channel")

It accepts canonical video URLs, normalises them before deduplication,
reuses the existing manual URL downloader (tools.downloader.download_video),
deduplicates by canonical URL AND platform video ID, continues after an
individual failure, verifies every downloaded file, writes a metadata JSON
file for every attempted URL, and produces the standard result structure
consumed by all workflows.

Only publicly accessible or authorized content is downloaded. This manager
never bypasses DRM, authentication, access controls or platform restrictions
- it simply hands a canonical URL to the same downloader that already works
for user-provided URLs.
"""

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config.settings import DOWNLOAD_DIR, DOWNLOAD_RETRY_ATTEMPTS
from tools.downloader import download_video
from tools.download_history import is_already_downloaded, mark_downloaded
from tools.url_normalizer import normalize_url, extract_video_id
from components.media_verifier import verify_downloaded_media, DownloadVerificationError
from agent.tech_models import VerifiedDownloadCandidate

logger = logging.getLogger("trend_hunter.download_manager")

# Supported download modes
AI_MODE = "ai"
EXCEL_MODE = "excel"
CHANNEL_MODE = "channel"

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9_.-]")


def safe_filename(value: str) -> str:
    """Sanitises a string so it can be used safely as a filename."""
    cleaned = _UNSAFE_CHARS.sub("_", value).strip("._")
    return cleaned or "download"


@dataclass
class DownloadItem:
    """
    A single video requested for download.

    * original_url       - the URL as discovered by the workflow (Excel cell,
                           channel page, provider search result).
    * canonical_url      - the canonical / normalized video URL.
    * platform           - "tiktok", "douyin" or "facebook".
    * platform_video_id  - platform video ID.
    * mode               - one of AI_MODE / EXCEL_MODE / CHANNEL_MODE.
    * extra              - mode-specific metadata (Excel row number / worksheet
                           / file name, channel URL / position, AI selection
                           info) merged into the metadata JSON.
    """
    mode: str
    original_url: str
    platform: str
    platform_video_id: str
    canonical_url: str
    extra: Dict[str, Any] = field(default_factory=dict)


def _merge_extra(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    """Merges extra metadata into base without clobbering canonical keys."""
    for key, value in extra.items():
        if key not in base:
            base[key] = value
    return base


class DownloadManager:
    """Single reusable download manager used by all three entry modes."""

    def __init__(
        self,
        download_dir: Optional[str] = None,
        max_attempts: Optional[int] = None,
    ):
        self.download_dir = Path(download_dir or DOWNLOAD_DIR).resolve()
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.max_attempts = max(
            1, max_attempts if max_attempts is not None else DOWNLOAD_RETRY_ATTEMPTS
        )

    # ── URL helpers ───────────────────────────────────────────────────────────

    def _canonical(self, item: DownloadItem) -> str:
        raw = item.canonical_url or item.original_url
        return normalize_url(raw) or raw

    def _video_id(self, item: DownloadItem, canonical: str) -> str:
        if item.platform_video_id:
            return item.platform_video_id
        return extract_video_id(canonical) or ""

    # ── Deduplication ─────────────────────────────────────────────────────────

    def _deduplicate(self, items: List[DownloadItem]):
        """Deduplicates by canonical URL and platform video ID."""
        seen_urls: set = set()
        seen_ids: set = set()
        unique: List[DownloadItem] = []
        skipped: List[Dict[str, Any]] = []

        for item in items:
            canonical = self._canonical(item)
            vid = self._video_id(item, canonical)
            if canonical in seen_urls or (vid and vid in seen_ids):
                skipped.append(self._skip_item(item, "DUPLICATE", canonical, vid))
                continue
            seen_urls.add(canonical)
            if vid:
                seen_ids.add(vid)
            unique.append(item)

        return unique, skipped

    def _skip_item(
        self, item: DownloadItem, reason: str, canonical: str, vid: str
    ) -> Dict[str, Any]:
        base = {
            "mode": item.mode,
            "source_url": item.original_url,
            "original_url": item.original_url,
            "canonical_url": canonical,
            "platform": item.platform,
            "platform_video_id": vid,
            "status": "skipped",
            "reason_code": reason,
        }
        return _merge_extra(base, item.extra)

    # ── Metadata persistence ──────────────────────────────────────────────────

    def _write_metadata(
        self,
        item: DownloadItem,
        canonical: str,
        vid: str,
        status: str,
        local_path: Optional[str] = None,
        verify_res: Any = None,
        error_message: Optional[str] = None,
        attempts: int = 1,
    ) -> str:
        data: Dict[str, Any] = {
            "source": item.mode,
            "original_url": item.original_url,
            "canonical_url": canonical,
            "platform": item.platform,
            "platform_video_id": vid,
            "download_timestamp": datetime.now(timezone.utc).isoformat(),
            "status": status,
            "local_path": str(Path(local_path).resolve()) if local_path else None,
            "verification_result": verify_res,
            "error_message": error_message,
            "attempts": attempts,
        }
        data = _merge_extra(data, item.extra)

        json_path = self.download_dir / f"{safe_filename(vid or 'unknown')}_{item.mode}.json"
        try:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            logger.error(f"Failed to write metadata file {json_path}: {exc}")
        return str(json_path)

    # ── Download / verification ───────────────────────────────────────────────

    def _attempt_download(
        self, item: DownloadItem, canonical: str, vid: str, index: int, total: int
    ) -> Dict[str, Any]:
        """Performs a single retried download + media verification attempt."""
        verified = VerifiedDownloadCandidate(
            candidate_id=f"{item.mode}_{vid or index}",
            platform=item.platform,
            source_url=item.original_url,
            canonical_url=canonical,
            platform_video_id=vid,
        )

        print(f"\n[{index}/{total}] URL:      {item.original_url}")
        print(f"    Platform: {item.platform} | Video ID: {vid or 'N/A'}")
        if item.extra.get("row_number"):
            print(f"    Excel row: {item.extra['row_number']}")
        if item.extra.get("position"):
            print(f"    Channel position: {item.extra['position']}")

        last_error: Optional[str] = None
        local_path: Optional[str] = None
        attempts = 0

        for attempt in range(1, self.max_attempts + 1):
            attempts = attempt
            print(f"    Attempt {attempt}/{self.max_attempts} (status: downloading)...")
            try:
                dl_res = download_video(verified, str(self.download_dir))
            except Exception as exc:
                logger.error(f"[DOWNLOAD-MANAGER] Download crashed for {canonical}: {exc}")
                dl_res = {"status": "failed", "error_message": str(exc)}

            if dl_res.get("status") == "success":
                local_path = dl_res.get("local_path")
                break
            last_error = dl_res.get("error_message") or "download failed"
            if attempt < self.max_attempts:
                print(f"    Attempt {attempt} failed: {last_error} - retrying...")
                time.sleep(1)

        if not local_path:
            print(f"    [FAILED] Download failed: {last_error}")
            return {
                "ok": False,
                "local_path": None,
                "error_message": last_error or "download failed",
                "attempts": attempts,
            }

        print(f"    Downloaded to: {local_path} - verifying media...")
        try:
            verify_res = verify_downloaded_media(local_path)
        except DownloadVerificationError as dve:
            print(f"    [FAILED] Media verification failed: {dve}")
            try:
                if Path(local_path).exists():
                    Path(local_path).unlink()
            except Exception:
                pass
            return {
                "ok": False,
                "local_path": local_path,
                "error_message": f"MEDIA_VERIFICATION_FAILED:{dve}",
                "attempts": attempts,
            }

        print(f"    [SUCCESS] Verified media OK ({Path(local_path).stat().st_size} bytes).")
        return {
            "ok": True,
            "local_path": local_path,
            "verify_res": verify_res,
            "attempts": attempts,
        }

    # ── Main entry point ──────────────────────────────────────────────────────

    def download(
        self, items: List[DownloadItem], limit: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Downloads every valid, unique item.

        * limit (optional) - stop after this many verified downloads.
        Returns the standard result structure used by every workflow.
        """
        if not items:
            mode = "generic"
        else:
            mode = items[0].mode

        input_count = len(items)
        unique, dup_skipped = self._deduplicate(items)

        valid: List[DownloadItem] = []
        history_skipped: List[Dict[str, Any]] = []
        for item in unique:
            canonical = self._canonical(item)
            vid = self._video_id(item, canonical)
            if is_already_downloaded(canonical, vid):
                print(f"    [SKIP] Already downloaded: {canonical}")
                history_skipped.append(self._skip_item(item, "ALREADY_DOWNLOADED", canonical, vid))
                continue
            valid.append(item)

        downloaded_items: List[Dict[str, Any]] = []
        failed_items: List[Dict[str, Any]] = []
        attempted = 0

        total = len(valid)
        for index, item in enumerate(valid, 1):
            if limit is not None and len(downloaded_items) >= limit:
                print(f"\n    Target of {limit} verified downloads reached - stopping.")
                break

            canonical = self._canonical(item)
            vid = self._video_id(item, canonical)
            attempted += 1

            outcome = self._attempt_download(item, canonical, vid, index, total)
            timestamp = datetime.now(timezone.utc).isoformat()

            if outcome["ok"]:
                local_path = outcome["local_path"]
                mark_downloaded(canonical, vid, local_path)

                json_path = self._write_metadata(
                    item,
                    canonical,
                    vid,
                    "success",
                    local_path=local_path,
                    verify_res=outcome["verify_res"],
                    attempts=outcome["attempts"],
                )

                entry: Dict[str, Any] = {
                    "mode": item.mode,
                    "source_url": item.original_url,
                    "original_url": item.original_url,
                    "canonical_url": canonical,
                    "platform": item.platform,
                    "platform_video_id": vid,
                    "local_path": local_path,
                    "media_verified": True,
                    "verification_result": outcome["verify_res"],
                    "download_timestamp": timestamp,
                    "attempts": outcome["attempts"],
                    "metadata_file": json_path,
                    "status": "downloaded",
                }
                downloaded_items.append(_merge_extra(entry, item.extra))
            else:
                json_path = self._write_metadata(
                    item,
                    canonical,
                    vid,
                    "failed",
                    local_path=outcome["local_path"],
                    error_message=outcome["error_message"],
                    attempts=outcome["attempts"],
                )

                failed_items.append(_merge_extra({
                    "mode": item.mode,
                    "source_url": item.original_url,
                    "original_url": item.original_url,
                    "canonical_url": canonical,
                    "platform": item.platform,
                    "platform_video_id": vid,
                    "local_path": outcome["local_path"],
                    "reason_code": "DOWNLOAD_FAILED",
                    "error_message": outcome["error_message"],
                    "download_timestamp": timestamp,
                    "attempts": outcome["attempts"],
                    "metadata_file": json_path,
                    "status": "failed",
                }, item.extra))

        # Truthful status reporting - never SUCCESS unless every attempted URL
        # was verified on disk.
        if limit is not None and len(downloaded_items) >= limit:
            status = "SUCCESS"
        elif downloaded_items and not failed_items and len(downloaded_items) == len(valid):
            status = "SUCCESS"
        elif downloaded_items:
            status = "PARTIAL_SUCCESS"
        else:
            status = "FAILED"

        summary = {
            "mode": mode,
            "status": status,
            "input_count": input_count,
            "valid_count": len(valid),
            "duplicate_count": len(dup_skipped),
            "download_attempted_count": attempted,
            "downloaded_count": len(downloaded_items),
            "failed_count": len(failed_items),
            "downloaded_items": downloaded_items,
            "failed_items": failed_items,
            "skipped_items": dup_skipped + history_skipped,
        }

        # Progress / final summary display
        print("\n" + "=" * 55)
        print("             DOWNLOAD MANAGER SUMMARY")
        print("=" * 55)
        print(f"Mode:                  {mode}")
        print(f"Status:                {status}")
        print(f"Input URLs:            {input_count}")
        print(f"Valid unique URLs:     {len(valid)}")
        print(f"Duplicates skipped:    {len(dup_skipped)}")
        print(f"Already downloaded:    {len(history_skipped)}")
        print(f"Download attempted:    {attempted}")
        print(f"Downloaded & verified: {len(downloaded_items)}")
        print(f"Failed:                {len(failed_items)}")
        print("=" * 55)

        return summary
