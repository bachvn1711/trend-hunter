import json
import logging
import math
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Literal
from pydantic import BaseModel, Field, ConfigDict
from config.settings import HERMES_RETRY_LIMIT
from tools.local_llm import query_hermes_llm, clean_and_parse_deepseek_json

logger = logging.getLogger("trend_hunter.hermes_selector")

# ── 1. Reason Code Definitions ───────────────────────────────────────────────

ReasonCode = Literal[
    "HIGH_VIEW_VELOCITY",
    "HIGH_GROWTH_ACCELERATION",
    "HIGH_SHARE_RATE",
    "HIGH_ENGAGEMENT_RATE",
    "RECENT_UPLOAD",
    "TOPIC_RELEVANT",
    "EMERGING_PATTERN",
    "LOW_CONFIDENCE",
    "INSUFFICIENT_DATA",
    "SATURATED_TREND",
]

# ── 2. Pydantic Validation Models ────────────────────────────────────────────

class RankedCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    trend_score: float = Field(ge=0, le=100)
    confidence: float = Field(ge=0, le=1)
    reason_codes: List[ReasonCode]


class RankingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected: List[RankedCandidate]


class SelectionValidationError(Exception):
    """Raised when validation rules fail."""
    pass

# ── 3. Deterministic Feature Calculations ────────────────────────────────────

def safe_rate(numerator: Optional[int], denominator: Optional[int]) -> Optional[float]:
    if numerator is None or denominator is None:
        return None
    if denominator <= 0:
        return None
    return float(numerator / denominator)


def calculate_age_hours(publish_time_str: str) -> float:
    try:
        # Parse ISO-8601 publish time
        pub_dt = datetime.fromisoformat(publish_time_str.replace("Z", "+00:00"))
        now_dt = datetime.now(timezone.utc)
        diff_seconds = (now_dt - pub_dt).total_seconds()
        return max(0.1, diff_seconds / 3600.0)
    except Exception:
        return 24.0  # default to 24 hours if unparseable


def compute_trend_features(candidate: Dict[str, Any]) -> Dict[str, Any]:
    views = candidate.get("views")
    likes = candidate.get("likes")
    comments = candidate.get("comments")
    shares = candidate.get("shares")
    publish_time = candidate.get("publish_time") or ""

    age_hours = calculate_age_hours(publish_time) if publish_time else 24.0

    engagement_num = (likes or 0) + (comments or 0) + (shares or 0)
    engagement_rate = safe_rate(engagement_num, views) or 0.0
    share_rate = safe_rate(shares, views) or 0.0
    view_velocity = safe_rate(views, int(math.ceil(age_hours))) or 0.0
    
    # Growth acceleration (can be estimated relative to average metrics)
    growth_acceleration = safe_rate(int(view_velocity), int(math.ceil(age_hours))) or 0.0

    return {
        "candidate_id": candidate["candidate_id"],
        "platform": candidate.get("platform", "unknown"),
        "title": candidate.get("title", ""),
        "caption": candidate.get("title", ""),  # Using title as caption
        "views": views or 0,
        "likes": likes or 0,
        "comments": comments or 0,
        "shares": shares or 0,
        "age_hours": round(age_hours, 2),
        "view_velocity": round(view_velocity, 2),
        "engagement_rate": round(engagement_rate, 4),
        "share_rate": round(share_rate, 4),
        "growth_acceleration": round(growth_acceleration, 2),
        "topic_relevance": 1.0  # default relevance placeholder
    }

# ── 4. Prompts ────────────────────────────────────────────────────────────────

_SELECTION_SYSTEM_PROMPT = """\
You are a video trend-ranking engine.

You receive a finite list of candidates.

Each candidate has an internal candidate_id.

STRICT RULES:

1. Select only candidate_id values that appear exactly in the input.
2. Never generate a new candidate_id.
3. Never create, modify, infer, reconstruct, normalize, or return a URL.
4. Never infer a platform video ID.
5. Never use list positions as IDs.
6. Never invent metrics.
7. If data is missing, lower confidence.
8. Return JSON only.
9. Follow the output schema exactly.
10. If no candidate qualifies, return an empty selected array.

Rank candidates using:

- view velocity;
- growth acceleration;
- share rate;
- engagement rate;
- recency;
- topic relevance;
- novelty;
- evidence of repeated trend patterns.

Do not treat a related caption as proof that a video is trending.
"""

_SELECTION_USER_TEMPLATE = """\
Analyze and rank the following technology video candidates. Select the best {target_count} trending videos for download.

Candidates (JSON):
{candidates_json}

Your output must be JSON matching the following schema EXACTLY:
{{
  "selected": [
    {{
      "candidate_id": "string",
      "trend_score": 0.0,
      "confidence": 0.0,
      "reason_codes": [
        "HIGH_VIEW_VELOCITY"
      ]
    }}
  ]
}}
"""

def build_selection_prompt(candidates: List[Dict[str, Any]], target_count: int = 5) -> str:
    # Compute deterministic trend features for the LLM
    llm_candidates = [compute_trend_features(c) for c in candidates]
    
    return _SELECTION_USER_TEMPLATE.format(
        target_count=target_count,
        candidates_json=json.dumps(llm_candidates, ensure_ascii=False, indent=2)
    )

# ── 5. Validation ─────────────────────────────────────────────────────────────

def validate_selected_candidate_ids(response: RankingResponse, input_candidate_ids: set) -> None:
    seen_ids = set()
    for selected in response.selected:
        cand_id = selected.candidate_id
        if cand_id not in input_candidate_ids:
            raise SelectionValidationError(f"LLM_UNKNOWN_CANDIDATE_ID:{cand_id}")
        if cand_id in seen_ids:
            raise SelectionValidationError(f"LLM_DUPLICATE_CANDIDATE_ID:{cand_id}")
        seen_ids.add(cand_id)

# ── 6. Fallbacks ──────────────────────────────────────────────────────────────

def heuristic_fallback_selection(candidates: List[Dict[str, Any]], target_count: int = 5) -> List[Dict[str, Any]]:
    # Rank candidates by engagement_rate * log1p(views)
    scored = []
    for c in candidates:
        features = compute_trend_features(c)
        score = features["engagement_rate"] * math.log1p(features["views"])
        scored.append((score, c))
    
    scored.sort(key=lambda x: x[0], reverse=True)
    top_candidates = [item for _, item in scored[:target_count]]

    selected_list = []
    for c in top_candidates:
        selected_list.append({
            "candidate_id": c["candidate_id"],
            "trend_score": min(100.0, float(c.get("engagement_rate", 0.0) * 100.0 + 50.0)),
            "confidence": 0.8,
            "reason_codes": ["HIGH_ENGAGEMENT_RATE", "TOPIC_RELEVANT"]
        })
    return selected_list

# ── 7. Selection Orchestrator ──────────────────────────────────────────────────

def select_videos_via_hermes(
    candidates: List[Dict[str, Any]],
    target_count: int = 5,
    retry_limit: int = 3,
) -> List[Dict[str, Any]]:
    input_candidate_ids = {c["candidate_id"] for c in candidates if c.get("candidate_id")}
    
    prompt = build_selection_prompt(candidates, target_count)
    last_error = None

    for attempt in range(1, retry_limit + 1):
        try:
            logger.info(
                f"[HERMES] Querying LLM for selection (attempt {attempt}/{retry_limit}) with {len(candidates)} candidates..."
            )
            raw_response = query_hermes_llm(
                prompt=prompt,
                system_prompt=_SELECTION_SYSTEM_PROMPT
            )
            
            # Check for URL string in raw response to reject hallucinated URLs
            if "http://" in raw_response or "https://" in raw_response:
                raise SelectionValidationError("LLM response contains forbidden URLs.")

            parsed = clean_and_parse_deepseek_json(raw_response)
            
            # Pydantic schema validation
            response_obj = RankingResponse.model_validate(parsed)
            
            # Validate candidate IDs presence and uniqueness
            validate_selected_candidate_ids(response_obj, input_candidate_ids)
            
            # Convert response to list of dicts
            return [item.model_dump() for item in response_obj.selected]

        except Exception as exc:
            last_error = exc
            logger.warning(f"[HERMES] Attempt {attempt} failed: {exc}")

    logger.error(f"[HERMES] All selection attempts failed. Fallback to heuristic. Last error: {last_error}")
    return heuristic_fallback_selection(candidates, target_count)
