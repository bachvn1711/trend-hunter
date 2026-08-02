import requests
from urllib.parse import urlparse
from components.url_validator.base import URLValidationResult
from components.url_validator.tiktok import validate_tiktok_url
from components.url_validator.douyin import validate_douyin_url
from components.url_validator.facebook import validate_facebook_url

ALLOWED_DOMAINS = {
    "tiktok.com", "www.tiktok.com", "m.tiktok.com", "vt.tiktok.com",
    "douyin.com", "www.douyin.com", "v.douyin.com",
    "facebook.com", "www.facebook.com", "fb.watch", "fb.gg"
}

def resolve_and_validate_url(url: str) -> URLValidationResult:
    if not url:
        return URLValidationResult(valid=False, reason_code="SOURCE_URL_MISSING")

    # Basic scheme checks
    try:
        parsed = urlparse(url)
    except ValueError:
        return URLValidationResult(valid=False, reason_code="MALFORMED_URL")

    if parsed.scheme not in {"http", "https"}:
        return URLValidationResult(valid=False, reason_code="INVALID_SCHEME")

    # Follow redirects defensively
    current_url = url
    visited = {current_url}
    max_redirects = 5
    redirect_count = 0

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    while redirect_count < max_redirects:
        try:
            curr_parsed = urlparse(current_url)
        except ValueError:
            return URLValidationResult(valid=False, reason_code="MALFORMED_URL")

        hostname = (curr_parsed.hostname or "").lower()
        domain_allowed = any(hostname == dom or hostname.endswith("." + dom) for dom in ALLOWED_DOMAINS)
        if not domain_allowed:
            if redirect_count == 0:
                return URLValidationResult(valid=False, reason_code="UNSUPPORTED_DOMAIN")
            else:
                return URLValidationResult(valid=False, reason_code="UNEXPECTED_REDIRECT_DOMAIN")

        # If it seems like a short URL or intermediate, we attempt to follow it
        is_short = ("vt.tiktok.com" in hostname or "v.douyin.com" in hostname or "fb.watch" in hostname)
        if is_short:
            try:
                resp = requests.head(current_url, headers=headers, allow_redirects=False, timeout=5)
                if resp.status_code in {301, 302, 303, 307, 308}:
                    next_url = resp.headers.get("Location")
                    if not next_url:
                        break
                    if next_url.startswith("//"):
                        next_url = "https:" + next_url
                    elif next_url.startswith("/"):
                        next_url = f"{curr_parsed.scheme}://{curr_parsed.netloc}{next_url}"
                    
                    if next_url in visited:
                        return URLValidationResult(valid=False, reason_code="REDIRECT_LOOP")
                    visited.add(next_url)
                    current_url = next_url
                    redirect_count += 1
                    continue
                else:
                    break
            except Exception:
                return URLValidationResult(valid=False, reason_code="SHORT_URL_RESOLUTION_FAILED")
        else:
            break

    # Now perform the domain-specific validations on the resolved URL
    try:
        final_parsed = urlparse(current_url)
    except ValueError:
        return URLValidationResult(valid=False, reason_code="MALFORMED_URL")

    final_host = (final_parsed.hostname or "").lower()
    
    result = None
    if any(domain in final_host for domain in ["tiktok.com"]):
        result = validate_tiktok_url(current_url)
    elif any(domain in final_host for domain in ["douyin.com"]):
        result = validate_douyin_url(current_url)
    elif any(domain in final_host for domain in ["facebook.com", "fb.watch"]):
        result = validate_facebook_url(current_url)
    else:
        result = URLValidationResult(valid=False, reason_code="UNSUPPORTED_DOMAIN")

    from config.settings import APP_MODE
    if APP_MODE == "LIVE" and result.valid:
        url_lower = current_url.lower()
        if any(x in url_lower for x in {"creator1", "creator2", "creator3", "creator4", "creator5", "creator6", "example.com"}) or \
           url_lower.endswith("/video/1") or url_lower.endswith("/video/2") or url_lower.endswith("/video/3") or url_lower.endswith("/video/4") or \
           "1234567890123456781" in url_lower or "1234567890123456782" in url_lower or "1234567890123456783" in url_lower:
            return URLValidationResult(valid=False, reason_code="PLACEHOLDER_PATTERN")

    return result
