"""
tools/hermes_selector.py
------------------------
Encapsulates LLM-based video selection for the URL-first Technology pipeline.

Responsibilities:
  - Build the exact selection prompt specified by the user.
  - Call query_hermes_llm() from tools.local_llm (shared Hermes client).
  - Strictly validate the returned JSON (count, uniqueness, URL presence, score range).
  - Retry on validation failures (up to retry_limit).
  - Fall back to a deterministic heuristic ranker if all retries fail.
"""

import json
import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger("trend_hunter.hermes_selector")

# ── Prompt ────────────────────────────────────────────────────────────────────

_SELECTION_SYSTEM_PROMPT = (
    "You are a video trend analyst. "
    "Respond ONLY with valid JSON – no markdown, no explanations."
)

_SELECTION_USER_TEMPLATE = """\
From the provided unique Technology video candidates, select exactly {target_count} videos \
that are currently trending and suitable for download.

Prioritize recent videos with strong engagement and diversity across creators and topics. \
Include Funny Technology and Smart Technology videos when relevant and available.

Hard rules:
- Select exactly {target_count} distinct videos.
- Never repeat a canonical URL or platform video ID.
- Never invent a URL or select a URL not present in the candidate list.
- Do not return duplicate titles from the same creator unless no diverse alternative exists.
- Each selected item must have a valid, publicly accessible video URL.
- Return JSON only, with no Markdown or explanation outside the JSON.

Required JSON schema:
{{
  "selected_videos": [
    {{
      "canonical_url": "string",
      "video_id": "string | null",
      "title": "string",
      "creator": "string | null",
      "subcategory": "funny_technology | smart_technology | technology",
      "trend_score": 0,
      "selection_reason": "string"
    }}
  ]
}}

Candidates (JSON):
{candidates_json}
"""


def build_selection_prompt(candidates: List[Dict[str, Any]], target_count: int = 5) -> str:
    """Serialises candidates into the user-facing selection prompt."""
    # Include only the fields relevant to the LLM's decision
    slim = []
    for c in candidates:
        slim.append({
            "canonical_url": c.get("canonical_url") or c.get("url"),
            "video_id": c.get("video_id"),
            "title": c.get("title", ""),
            "creator": c.get("creator", ""),
            "platform": c.get("platform", ""),
            "views": c.get("views", 0),
            "likes": c.get("likes", 0),
            "comments": c.get("comments", 0),
            "shares": c.get("shares", 0),
            "engagement_rate": c.get("engagement_rate", 0.0),
            "publish_time": c.get("publish_time", ""),
        })
    return _SELECTION_USER_TEMPLATE.format(
        target_count=target_count,
        candidates_json=json.dumps(slim, ensure_ascii=False, indent=2),
    )


# ── Validation ────────────────────────────────────────────────────────────────

class SelectionValidationError(Exception):
    """Raised when the LLM response fails a hard validation rule."""


def validate_selection(
    raw_json: Dict[str, Any],
    candidate_urls: set,
    target_count: int = 5,
) -> List[Dict[str, Any]]:
    """
    Validates the parsed LLM JSON against all hard rules.

    Returns the list of selected video dicts if valid.
    Raises SelectionValidationError with a descriptive message on failure.
    """
    selections = raw_json.get("selected_videos")
    if not isinstance(selections, list):
        raise SelectionValidationError(
            "Response missing 'selected_videos' list."
        )

    if len(selections) != target_count:
        raise SelectionValidationError(
            f"Expected exactly {target_count} selections, got {len(selections)}."
        )

    seen_urls: set = set()
    seen_ids: set = set()

    for i, item in enumerate(selections):
        canonical_url = item.get("canonical_url", "").strip()
        video_id = item.get("video_id")

        # URL must be present and exist in the candidate pool
        if not canonical_url:
            raise SelectionValidationError(
                f"Selection #{i+1} has no canonical_url."
            )
        if canonical_url not in candidate_urls:
            raise SelectionValidationError(
                f"Selection #{i+1} URL not in candidate pool: {canonical_url}"
            )

        # No duplicate canonical URLs
        if canonical_url in seen_urls:
            raise SelectionValidationError(
                f"Duplicate canonical_url at selection #{i+1}: {canonical_url}"
            )
        seen_urls.add(canonical_url)

        # No duplicate video IDs (if provided)
        if video_id:
            if video_id in seen_ids:
                raise SelectionValidationError(
                    f"Duplicate video_id at selection #{i+1}: {video_id}"
                )
            seen_ids.add(video_id)

        # Trend score must be an integer in [0, 100]
        trend_score = item.get("trend_score")
        try:
            score_int = int(trend_score)
        except (TypeError, ValueError):
            raise SelectionValidationError(
                f"Selection #{i+1} trend_score is not an integer: {trend_score!r}"
            )
        if not (0 <= score_int <= 100):
            raise SelectionValidationError(
                f"Selection #{i+1} trend_score out of range: {score_int}"
            )

        # Normalise score to int
        item["trend_score"] = score_int

        # Subcategory must be one of the allowed values
        allowed_subcats = {"funny_technology", "smart_technology", "technology"}
        subcat = str(item.get("subcategory", "technology")).lower().replace(" ", "_")
        if subcat not in allowed_subcats:
            subcat = "technology"
        item["subcategory"] = subcat

    return selections


# ── Heuristic fallback ────────────────────────────────────────────────────────

def heuristic_fallback_selection(
    candidates: List[Dict[str, Any]], target_count: int = 5
) -> List[Dict[str, Any]]:
    """
    Ranks candidates by engagement_rate × log1p(views) and picks the top
    *target_count* unique entries.  Returns them in the same dict format as
    validate_selection().
    """
    import math

    scored = []
    seen_urls: set = set()
    for c in candidates:
        url = c.get("canonical_url") or c.get("url", "")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        score = float(c.get("engagement_rate", 0)) * math.log1p(
            float(c.get("views", 0))
        )
        scored.append((score, c))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = [item for _, item in scored[:target_count]]

    results = []
    for c in top:
        # Infer subcategory from title keywords
        title_lower = (c.get("title") or "").lower()
        if any(k in title_lower for k in ["funny", "fail", "comedy", "prank", "meme", "搞笑", "手残"]):
            subcat = "funny_technology"
        elif any(k in title_lower for k in ["smart", "gadget", "ai", "auto", "智能", "未来", "效率"]):
            subcat = "smart_technology"
        else:
            subcat = "technology"

        results.append({
            "canonical_url": c.get("canonical_url") or c.get("url"),
            "video_id": c.get("video_id"),
            "title": c.get("title", ""),
            "creator": c.get("creator", ""),
            "subcategory": subcat,
            "trend_score": min(100, int(float(c.get("engagement_rate", 50)))),
            "selection_reason": "Heuristic fallback: top engagement × reach score.",
        })

    return results


# ── Main selector ─────────────────────────────────────────────────────────────

def select_videos_via_hermes(
    candidates: List[Dict[str, Any]],
    target_count: int = 5,
    retry_limit: int = 3,
) -> List[Dict[str, Any]]:
    """
    Sends deduplicated candidates to the Hermes / DeepSeek R1 endpoint and
    returns exactly *target_count* validated video selection dicts.

    Falls back to heuristic ranking if all retries fail.
    """
    from tools.local_llm import query_hermes_llm, clean_and_parse_deepseek_json

    # Build the set of canonical URLs for validation
    candidate_urls = {
        c.get("canonical_url") or c.get("url") for c in candidates
    }
    candidate_urls.discard(None)
    candidate_urls.discard("")

    prompt = build_selection_prompt(candidates, target_count)
    last_error: Optional[Exception] = None

    for attempt in range(1, retry_limit + 1):
        try:
            logger.info(
                f"[HERMES] Sending {len(candidates)} candidates for LLM selection "
                f"(attempt {attempt}/{retry_limit})…"
            )
            raw_response = query_hermes_llm(
                prompt=prompt,
                system_prompt=_SELECTION_SYSTEM_PROMPT,
            )
            parsed = clean_and_parse_deepseek_json(raw_response)
            selections = validate_selection(parsed, candidate_urls, target_count)
            logger.info(
                f"[HERMES] LLM selected {len(selections)} videos successfully."
            )
            return selections

        except SelectionValidationError as ve:
            last_error = ve
            logger.warning(
                f"[HERMES] Attempt {attempt} failed validation: {ve}. "
                + ("Retrying…" if attempt < retry_limit else "All retries exhausted.")
            )
        except Exception as exc:
            last_error = exc
            logger.warning(
                f"[HERMES] Attempt {attempt} failed ({type(exc).__name__}): {exc}. "
                + ("Retrying…" if attempt < retry_limit else "All retries exhausted.")
            )

    logger.error(
        f"[HERMES] All {retry_limit} selection attempts failed. "
        f"Using heuristic fallback. Last error: {last_error}"
    )
    return heuristic_fallback_selection(candidates, target_count)
