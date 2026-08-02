import re
from urllib.parse import urlparse
from components.url_validator.base import URLValidationResult

DOUYIN_VIDEO_ID_PATTERN = re.compile(r"/video/(\d{10,})")

def validate_douyin_url(url: str) -> URLValidationResult:
    try:
        parsed = urlparse(url)
    except ValueError:
        return URLValidationResult(valid=False, reason_code="MALFORMED_URL")

    hostname = (parsed.hostname or "").lower()
    if hostname not in {"douyin.com", "www.douyin.com"}:
        return URLValidationResult(valid=False, reason_code="UNSUPPORTED_DOMAIN")

    match = DOUYIN_VIDEO_ID_PATTERN.search(parsed.path)
    if not match:
        return URLValidationResult(
            valid=False,
            platform="douyin",
            reason_code="INVALID_DOUYIN_VIDEO_PATH"
        )

    return URLValidationResult(
        valid=True,
        platform="douyin",
        platform_video_id=match.group(1),
        normalized_url=url
    )
