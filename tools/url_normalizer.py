"""
tools/url_normalizer.py
-----------------------
Stateless URL normalisation and video-ID extraction utilities.

Supported platforms: TikTok, Douyin, Facebook (Reels).
"""

import re
from urllib.parse import urlparse, urlunparse, urlencode, parse_qs
from typing import Optional

# Tracking / session parameters to strip from query strings
_STRIP_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term",
    "fbclid", "igshid", "refer", "referer", "web_id", "sender_device",
    "is_from_webapp", "is_copy_url", "lang", "app_language",
    "_nc_cat", "_nc_sid", "_nc_ohc", "_nc_ht", "oh", "oe",
    "share_app_id", "share_link_id", "sharer_format",
}


def normalize_url(url: str) -> str:
    """
    Returns a canonical URL by:
    1. Stripping recognised tracking / session query parameters.
    2. Removing the URL fragment (#...).
    3. Lower-casing scheme and host.
    4. Removing trailing slashes from the path (except root).

    Does NOT follow redirects (that would require a network call).
    """
    if not url:
        return url

    url = url.strip()

    # Handle protocol-relative URLs
    if url.startswith("//"):
        url = "https:" + url

    try:
        parsed = urlparse(url)
    except Exception:
        return url

    # Normalise scheme and host
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()

    # Remove www. prefix inconsistency for douyin (keep www for tiktok/facebook)
    # Keep as-is; just lower-case is enough for canonical comparison.

    # Strip tracking params from query string
    if parsed.query:
        qs = parse_qs(parsed.query, keep_blank_values=True)
        filtered = {k: v for k, v in qs.items() if k.lower() not in _STRIP_PARAMS}
        # Re-encode deterministically (sorted keys for stable comparison)
        new_query = urlencode(
            {k: v[0] for k, v in sorted(filtered.items())},
            quote_via=lambda s, safe, encoding, errors: s,
        ) if filtered else ""
    else:
        new_query = ""

    # Strip fragment
    path = parsed.path.rstrip("/") or "/"

    canonical = urlunparse((scheme, netloc, path, parsed.params, new_query, ""))
    return canonical


def extract_video_id(url: str) -> Optional[str]:
    """
    Extracts the platform-specific video ID from a URL.

    Supported patterns:
    - TikTok:  /@<creator>/video/<id>
    - Douyin:  /video/<id>
    - Facebook: /reel/<id>  or  /videos/<id>
    """
    if not url:
        return None

    # TikTok / Douyin – numeric ID in /video/<id> segment
    m = re.search(r"/video/(\d+)", url)
    if m:
        return m.group(1)

    # Facebook /reel/<id>
    m = re.search(r"/reel/(\d+)", url)
    if m:
        return m.group(1)

    # Facebook /videos/<id>
    m = re.search(r"/videos/(\d+)", url)
    if m:
        return m.group(1)

    return None


def normalize_title_creator(title: str, creator: str) -> str:
    """Returns a lower-cased, whitespace-collapsed string for fuzzy dedup."""
    combined = f"{creator}||{title}".lower()
    return re.sub(r"\s+", " ", combined).strip()


def generate_candidate_id(platform: str, source_url: str) -> str:
    import hashlib
    raw = f"{platform}:{source_url}".encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:24]
    return f"cand_{digest}"

