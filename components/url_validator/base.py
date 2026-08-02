from dataclasses import dataclass
from typing import Optional

@dataclass(frozen=True)
class URLValidationResult:
    valid: bool
    platform: Optional[str] = None
    platform_video_id: Optional[str] = None
    normalized_url: Optional[str] = None
    reason_code: Optional[str] = None
