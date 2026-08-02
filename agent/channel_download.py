"""
agent/channel_download.py
-------------------------
Option 3: download videos discovered on a TikTok / Douyin / Facebook channel.

Discovery is handled by tools.channel_discovery and downloading is performed
by the shared tools.download_manager - no second downloader implementation.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config.settings import OUTPUT_DIR, APP_MODE
from tools.channel_discovery import discover_channel_videos, ChannelAccessError
from tools.download_manager import DownloadManager, DownloadItem, CHANNEL_MODE
from database.db_manager import init_db

logger = logging.getLogger("trend_hunter.channel_download")


def build_channel_items(
    discovery: Dict[str, Any], videos: Optional[List[Dict[str, Any]]] = None
) -> List[DownloadItem]:
    """Builds DownloadItem objects from discovered channel videos."""
    items: List[DownloadItem] = []
    for v in videos or discovery.get("videos", []):
        items.append(DownloadItem(
            mode=CHANNEL_MODE,
            original_url=v.get("original_url") or v.get("url") or "",
            platform=v.get("platform") or discovery.get("platform", ""),
            platform_video_id=v.get("platform_video_id") or "",
            canonical_url=v.get("canonical_url") or v.get("original_url") or "",
            extra={
                "channel_url": discovery.get("channel_url", ""),
                "channel_id": discovery.get("channel_id", ""),
                "discovery_timestamp": discovery.get("discovery_timestamp", ""),
                "position": v.get("position"),
                "title": v.get("title") or "",
                "creator": v.get("creator") or "",
            },
        ))
    return items


def print_channel_preview(discovery: Dict[str, Any]) -> None:
    """Prints the numbered list of discovered videos before any download."""
    videos = discovery.get("videos", [])
    print("\n" + "=" * 50)
    print("               CHANNEL DOWNLOAD PREVIEW")
    print("=" * 50)
    print(f"Channel:   {discovery.get('channel_url', '')}")
    print(f"Platform:  {discovery.get('platform', '')}")
    print(f"Channel:   {discovery.get('channel_id', '')}")
    print(f"Videos:    {discovery.get('video_count', len(videos))}")
    print("=" * 50)
    for v in videos:
        print(f"  {v.get('position', 0):>2}. {v.get('canonical_url') or v.get('original_url') or ''}")
        title = v.get("title") or ""
        if title:
            print(f"      {title[:80]}")


def select_channel_videos(discovery: Dict[str, Any]) -> Optional[int]:
    """
    Interactive selection for the channel flow: download ALL, first N, or cancel.
    Returns the number of videos to download, or None to cancel.
    """
    videos = discovery.get("videos", [])
    total = len(videos)
    if total == 0:
        return None
    while True:
        choice = input(
            f"\n[*] Found {total} video(s). Download [A]ll, first [N], or [C]ancel? (default A): "
        ).strip().lower()
        if not choice or choice in {"a", "all"}:
            return total
        if choice in {"c", "cancel"}:
            return None
        try:
            n = int(choice)
        except ValueError:
            print(f"[!] Please enter 'A', a number 1-{total}, or 'C'.")
            continue
        if 1 <= n <= total:
            return n
        print(f"[!] Number must be between 1 and {total}.")


def run_channel_download(
    channel_url: str,
    selected_count: Optional[int] = None,
    videos: Optional[List[Dict[str, Any]]] = None,
    max_videos: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Discovers videos on a channel (or uses the provided list) and downloads
    them through the shared DownloadManager.

    * selected_count - when provided, only the first N discovered videos are
      downloaded (N between 1 and the hard maximum of 20).
    * videos - pre-discovered list used by the interactive preview flow.
    """
    init_db()
    timestamp = datetime.now(timezone.utc).isoformat()

    if videos is None:
        discovery = discover_channel_videos(channel_url, max_videos=max_videos)
    else:
        discovery = {
            "platform": videos[0].get("platform", "") if videos else "",
            "channel_url": channel_url,
            "channel_id": "",
            "discovery_timestamp": timestamp,
            "video_count": len(videos),
            "videos": videos,
        }

    videos = discovery.get("videos", [])
    if selected_count is not None:
        videos = videos[: max(0, selected_count)]

    items = build_channel_items(discovery, videos)
    print(f"\n[*] Downloading {len(items)} video(s) from channel "
          f"{discovery.get('channel_url', channel_url)}...")

    manager = DownloadManager()
    result = manager.download(items)

    # Channel metadata
    result["channel_url"] = discovery.get("channel_url", channel_url)
    result["platform"] = discovery.get("platform", "")
    result["channel_id"] = discovery.get("channel_id", "")
    result["discovery_timestamp"] = discovery.get("discovery_timestamp", timestamp)
    result["evidence"] = {
        "discovery_source": "channel_pagination",
        "retrieved_at": timestamp,
        "channel_url": discovery.get("channel_url", channel_url),
        "channel_id": discovery.get("channel_id", ""),
        "discovered_video_count": discovery.get("video_count", len(videos)),
    }

    # Legacy aliases used by older report renderers
    result["execution_status"] = result["status"]
    result["valid_unique_count"] = result["valid_count"]
    result["media_verified_count"] = result["downloaded_count"]
    result["download_failed_count"] = result["failed_count"]

    _save_report(result)
    return result


def _save_report(result: Dict[str, Any]) -> None:
    today_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = OUTPUT_DIR / f"summary_channel_{today_str}.json"
    try:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        logger.info(f"Channel execution summary saved to {report_path}")
    except Exception as exc:
        logger.error(f"Failed to save channel execution report: {exc}")
