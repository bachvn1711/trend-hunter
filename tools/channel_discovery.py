"""
tools/channel_discovery.py
--------------------------
Channel / profile / page video discovery for TikTok, Douyin and Facebook.

Discovery uses the platform's real channel pagination (infinite scroll driven
by a headless browser). No synthetic IDs, no generated URLs and no fake
pagination. At most ``CHANNEL_MAX_VIDEOS`` videos are collected per request.

In TEST mode a mock channel fallback is allowed; in LIVE mode a failed or
empty scrape is reported truthfully.
"""

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, parse_qs

from config.settings import USE_MOCK_FALLBACK, CHANNEL_MAX_VIDEOS
from tools.url_normalizer import normalize_url, extract_video_id

logger = logging.getLogger("trend_hunter.channel_discovery")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class ChannelAccessError(Exception):
    """Raised when a channel cannot be accessed, paginated or scraped."""


# ── Platform detection ────────────────────────────────────────────────────────

def detect_platform(url: str) -> Optional[str]:
    """Returns 'tiktok', 'douyin' or 'facebook' for a supported channel URL."""
    if not url:
        return None
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return None
    if "tiktok.com" in host:
        return "tiktok"
    if "douyin.com" in host:
        return "douyin"
    if "facebook.com" in host or "fb.watch" in host:
        return "facebook"
    return None


# ── Channel URL helpers ───────────────────────────────────────────────────────

def normalize_channel_url(url: str) -> str:
    """Removes tracking / session parameters where safe."""
    return normalize_url(url)


def is_channel_url(url: str, platform: Optional[str] = None) -> bool:
    """
    Verifies that a URL points at a channel / profile / page and NOT at a
    single video.
    """
    if not url:
        return False
    platform = platform or detect_platform(url)
    if not platform:
        return False

    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    path = parsed.path

    if platform == "tiktok":
        if "/video/" in path or extract_video_id(url):
            return False
        return bool(re.match(r"^/@[^/]+", path))

    if platform == "douyin":
        if "/video/" in path or extract_video_id(url):
            return False
        return bool(re.match(r"^/(?:user/|@)[^/]+", path))

    if platform == "facebook":
        if "/reel/" in path or "/videos/" in path or "/watch" in path or extract_video_id(url):
            return False
        if path.startswith("/profile.php"):
            return "id" in parse_qs(parsed.query)
        segments = [s for s in path.split("/") if s]
        if not segments:
            return False
        return segments[0] not in {"login", "recover", "watch", "reel", "videos"}

    return False


def extract_channel_id(url: str, platform: Optional[str] = None) -> str:
    """Extracts the channel / profile / page ID or username from a URL."""
    if not url:
        return ""
    platform = platform or detect_platform(url)
    try:
        parsed = urlparse(url)
    except ValueError:
        return ""
    path = parsed.path

    if platform == "tiktok":
        m = re.search(r"/@([^/]+)", path)
        return m.group(1) if m else ""

    if platform == "douyin":
        m = re.search(r"/(?:user|@)([^/]+)", path)
        return m.group(1) if m else ""

    if platform == "facebook":
        if path.startswith("/profile.php"):
            return parse_qs(parsed.query).get("id", [""])[0]
        segments = [s for s in path.split("/") if s and s not in {"reels", "videos", "posts"}]
        return segments[0] if segments else ""

    return ""


# ── Discovery ─────────────────────────────────────────────────────────────────

def discover_channel_videos(
    channel_url: str, max_videos: Optional[int] = None
) -> Dict[str, Any]:
    """
    Discovers real public videos published on a channel / profile / page.

    Returns a dict with channel metadata plus a list of videos, or raises
    ChannelAccessError with the real reason.
    """
    if max_videos is None:
        max_videos = CHANNEL_MAX_VIDEOS
    max_videos = min(max(max_videos, 1), CHANNEL_MAX_VIDEOS)

    platform = detect_platform(channel_url)
    if not platform:
        raise ChannelAccessError("UNSUPPORTED_PLATFORM")

    normalized = normalize_channel_url(channel_url)
    if not is_channel_url(normalized, platform):
        raise ChannelAccessError("NOT_A_CHANNEL_URL")

    channel_id = extract_channel_id(normalized, platform)
    discovery_timestamp = datetime.now(timezone.utc).isoformat()

    try:
        raw_videos = _scrape_channel_videos(normalized, platform, max_videos)
    except Exception as exc:
        if USE_MOCK_FALLBACK:
            logger.warning(f"[CHANNEL] Scrape failed ({exc}); using TEST mock channel data.")
            raw_videos = _mock_channel_videos(platform, max_videos)
        else:
            raise ChannelAccessError(f"CHANNEL_SCRAPE_FAILED:{exc}") from exc

    if not raw_videos:
        if USE_MOCK_FALLBACK:
            raw_videos = _mock_channel_videos(platform, max_videos)
        else:
            raise ChannelAccessError("NO_VIDEOS_FOUND")

    # Deduplicate by canonical URL and platform video ID, preserve discovery order.
    seen_urls: set = set()
    seen_ids: set = set()
    videos: List[Dict[str, Any]] = []

    for v in raw_videos:
        canonical = normalize_url(v.get("canonical_url") or v.get("url") or "")
        vid = v.get("platform_video_id") or extract_video_id(canonical) or ""

        if not canonical:
            continue
        if canonical in seen_urls or (vid and vid in seen_ids):
            continue

        seen_urls.add(canonical)
        if vid:
            seen_ids.add(vid)

        videos.append({
            "position": len(videos) + 1,
            "original_url": v.get("url") or canonical,
            "canonical_url": canonical,
            "platform_video_id": vid,
            "platform": platform,
            "title": v.get("title") or "",
            "creator": v.get("creator") or channel_id,
        })
        if len(videos) >= max_videos:
            break

    return {
        "platform": platform,
        "channel_url": normalized,
        "channel_id": channel_id,
        "discovery_timestamp": discovery_timestamp,
        "video_count": len(videos),
        "videos": videos,
    }


def _scrape_channel_videos(
    channel_url: str, platform: str, max_videos: int
) -> List[Dict[str, Any]]:
    """Real browser-driven channel pagination using the platform's pages."""
    from playwright.sync_api import sync_playwright

    records: List[Dict[str, Any]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=USER_AGENT)
        page = context.new_page()

        logger.info(f"[CHANNEL] Navigating to {channel_url}")
        page.goto(channel_url, wait_until="networkidle", timeout=25000)
        page.wait_for_timeout(3000)

        # Real infinite-scroll pagination (the platform's own pagination).
        for _ in range(6):
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(1200)

        if platform == "tiktok":
            elements = page.locator("a[href*='/video/']").all()
        elif platform == "douyin":
            elements = page.locator("a[href*='/video/']").all()
        elif platform == "facebook":
            elements = page.locator("a[href*='/reel/']").all() + page.locator(
                "a[href*='/videos/']"
            ).all()
        else:
            elements = []
        logger.info(f"[CHANNEL] Found {len(elements)} candidate video links.")

        for element in elements:
            if len(records) >= max_videos:
                break
            href = element.get_attribute("href")
            if not href:
                continue
            if href.startswith("//"):
                full = "https:" + href
            elif href.startswith("/"):
                full = f"https://www.{platform}.com{href}"
            else:
                full = href

            canonical = normalize_url(full)
            vid = extract_video_id(canonical)
            if not vid:
                continue
            if any(r.get("platform_video_id") == vid for r in records):
                continue

            records.append({
                "url": canonical,
                "canonical_url": canonical,
                "platform_video_id": vid,
                "title": "",
                "creator": "",
            })

        browser.close()

    if not records:
        raise ChannelAccessError("NO_VIDEOS_FOUND")
    return records


def _mock_channel_videos(platform: str, max_videos: int) -> List[Dict[str, Any]]:
    """TEST-mode-only mock channel fallback (never used in LIVE mode)."""
    from config.mock_data import ALL_MOCK_VIDEOS

    return [v for v in ALL_MOCK_VIDEOS if v.get("platform") == platform][:max_videos]
