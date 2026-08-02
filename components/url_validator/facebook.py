import re
from urllib.parse import urlparse
from components.url_validator.base import URLValidationResult

FACEBOOK_REEL_ID_PATTERN = re.compile(r"/reel/(\d{10,})")
FACEBOOK_VIDEO_ID_PATTERN = re.compile(r"/videos/(\d{10,})")

def validate_facebook_url(url: str) -> URLValidationResult:
    try:
        parsed = urlparse(url)
    except ValueError:
        return URLValidationResult(valid=False, reason_code="MALFORMED_URL")

    hostname = (parsed.hostname or "").lower()
    if not any(domain in hostname for domain in ["facebook.com", "fb.watch"]):
        return URLValidationResult(valid=False, reason_code="UNSUPPORTED_DOMAIN")

    # If it is a short link, base validator / service should resolve it. But we can still search for matches.
    match = FACEBOOK_REEL_ID_PATTERN.search(parsed.path) or FACEBOOK_VIDEO_ID_PATTERN.search(parsed.path)
    if not match:
        return URLValidationResult(
            valid=False,
            platform="facebook",
            reason_code="INVALID_FACEBOOK_VIDEO_PATH"
        )

    return URLValidationResult(
        valid=True,
        platform="facebook",
        platform_video_id=match.group(1),
        normalized_url=url
    )
