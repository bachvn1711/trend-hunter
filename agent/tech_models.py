from dataclasses import dataclass
from datetime import datetime
from typing import Optional

@dataclass(frozen=True)
class VideoCandidate:
    candidate_id: str
    platform: str
    source_url: str
    discovered_at: datetime

    platform_video_id: Optional[str] = None
    canonical_url: Optional[str] = None

    title: Optional[str] = None
    caption: Optional[str] = None
    creator_name: Optional[str] = None

    views: Optional[int] = None
    likes: Optional[int] = None
    comments: Optional[int] = None
    shares: Optional[int] = None

    published_at: Optional[datetime] = None


@dataclass(frozen=True)
class VerifiedDownloadCandidate:
    candidate_id: str
    platform: str
    source_url: str
    canonical_url: str
    platform_video_id: str
