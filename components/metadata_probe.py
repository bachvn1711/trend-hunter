import logging
from dataclasses import dataclass
from typing import Optional
import yt_dlp
from config.settings import USE_MOCK_FALLBACK
from config.mock_data import ALL_MOCK_VIDEOS

logger = logging.getLogger("trend_hunter.metadata_probe")

@dataclass(frozen=True)
class VerifiedVideoMetadata:
    platform: str
    platform_video_id: str
    canonical_url: str
    title: Optional[str]
    creator_name: Optional[str]
    duration_seconds: Optional[float]


class MetadataProbe:
    def extract(self, url: str) -> Optional[VerifiedVideoMetadata]:
        # Clean URL to match mock data
        url_lower = url.lower()
        
        # Determine platform
        platform = "unknown"
        if "tiktok.com" in url_lower:
            platform = "tiktok"
        elif "douyin.com" in url_lower:
            platform = "douyin"
        elif "facebook.com" in url_lower or "fb.watch" in url_lower:
            platform = "facebook"

        # Check mock fallback first or if standard extraction fails
        if USE_MOCK_FALLBACK:
            for v in ALL_MOCK_VIDEOS:
                if v["url"] == url or v["video_id"] in url:
                    logger.info(f"[PROBE] Found mock metadata match for URL: {url}")
                    # Construct canonical url
                    canon_url = v["url"]
                    return VerifiedVideoMetadata(
                        platform=v.get("platform", platform),
                        platform_video_id=v["video_id"],
                        canonical_url=canon_url,
                        title=v.get("title"),
                        creator_name=v.get("creator"),
                        duration_seconds=float(v.get("duration", 30.0))
                    )

        # Standard extraction using yt-dlp (only metadata extraction, no download)
        ydl_opts = {
            "extract_flat": True,
            "skip_download": True,
            "quiet": True,
            "no_warnings": True,
        }
        try:
            logger.info(f"[PROBE] Probing live metadata for URL: {url}")
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    return None
                
                video_id = info.get("id")
                if not video_id:
                    return None
                
                # Retrieve canonical form
                # For TikTok: https://www.tiktok.com/@<creator>/video/<id>
                creator = info.get("uploader") or info.get("creator") or info.get("channel") or "unknown"
                webpage_url = info.get("webpage_url") or url
                
                canonical_url = webpage_url
                if platform == "tiktok" and creator != "unknown":
                    canonical_url = f"https://www.tiktok.com/@{creator}/video/{video_id}"
                
                duration = info.get("duration")
                duration_val = float(duration) if duration is not None else None
                
                return VerifiedVideoMetadata(
                    platform=platform,
                    platform_video_id=str(video_id),
                    canonical_url=canonical_url,
                    title=info.get("title"),
                    creator_name=creator,
                    duration_seconds=duration_val
                )
        except Exception as e:
            logger.warning(f"[PROBE] yt-dlp metadata probe failed for {url}: {e}")
            return None
