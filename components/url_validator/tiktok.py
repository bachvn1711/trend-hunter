import re
from urllib.parse import urlparse
from components.url_validator.base import URLValidationResult

TIKTOK_VIDEO_ID_PATTERN = re.compile(r"/video/(\d{10,})")

def validate_tiktok_url(url: str) -> URLValidationResult:
    try:
        parsed = urlparse(url)
    except ValueError:
        return URLValidationResult(valid=False, reason_code="MALFORMED_URL")

    hostname = (parsed.hostname or "").lower()
    if hostname not in {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}:
        return URLValidationResult(valid=False, reason_code="UNSUPPORTED_DOMAIN")

    match = TIKTOK_VIDEO_ID_PATTERN.search(parsed.path)
    if not match:
        return URLValidationResult(
            valid=False,
            platform="tiktok",
            reason_code="INVALID_TIKTOK_VIDEO_PATH"
        )

    return URLValidationResult(
        valid=True,
        platform="tiktok",
        platform_video_id=match.group(1),
        normalized_url=url
    )
