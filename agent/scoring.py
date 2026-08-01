import logging
import math
from datetime import datetime
from typing import Dict, Any, Tuple
from config.settings import SCORING_WEIGHTS, VIRAL_SCORE_THRESHOLD
from database.models import VideoRecord
from tools.local_llm import analyze_trend_metadata

logger = logging.getLogger("trend_hunter.scoring")

def calculate_viral_score(record: VideoRecord) -> Tuple[float, Dict[str, Any]]:
    """
    Computes a viral score from 0 to 100 based on:
    - 30% Engagement Rate
    - 20% Velocity (views growth over time)
    - 15% View Scale
    - 15% Comment Ratio (>2% is high)
    - 10% Topic Relevance (from LLM / heuristic)
    - 10% Novelty (from LLM / heuristic)
    
    Returns a tuple of (final_score, breakdown_details).
    """
    logger.info(f"Calculating viral score for video: {record.url}")
    
    # 1. Engagement Rate (0 - 100)
    # Target: 10% engagement rate is stellar
    eng_rate = record.engagement_rate
    eng_score = min((eng_rate / 10.0) * 100.0, 100.0)
    
    # 2. Velocity (0 - 100)
    # Views growth relative to age in hours. Younger videos with high views get highest score.
    velocity_score = 0.0
    try:
        # Parse publish time
        # Strip 'Z' suffix for Python datetime parsing if necessary
        pub_str = record.publish_time
        if pub_str.endswith("Z"):
            pub_str = pub_str[:-1]
        
        pub_dt = datetime.fromisoformat(pub_str)
        now_dt = datetime.utcnow()
        
        age_hours = max((now_dt - pub_dt).total_seconds() / 3600.0, 0.5) # Minimum 30 mins to avoid division by zero
        
        views_per_hour = record.views / age_hours
        
        if age_hours <= 48.0:
            # Under 48 hours: scale by views per hour. 5k/hr is top velocity.
            velocity_score = min((views_per_hour / 5000.0) * 100.0, 100.0)
        else:
            # Over 48 hours: apply age decay. 10k/hr is top velocity, decayed by age.
            base_vel = min((views_per_hour / 10000.0) * 100.0, 100.0)
            decay_factor = 48.0 / age_hours
            velocity_score = base_vel * decay_factor
            
    except Exception as e:
        logger.warning(f"Failed to calculate velocity for {record.url}: {e}. Assigning default velocity score.")
        velocity_score = 50.0

    # 3. View Scale (0 - 100)
    # Logarithmic scale so view counts across multiple orders of magnitude are graded fairly.
    # 1K views = 0 pts, 10K = 25 pts, 100K = 50 pts, 1M = 75 pts, 10M = 100 pts.
    views_score = 0.0
    if record.views > 1000:
        views_score = min(max(math.log10(record.views) - 3.0, 0.0) / 4.0 * 100.0, 100.0)
        
    # 4. Comment Ratio (0 - 100)
    # Target: >2% comment ratio indicates high discussion / engagement
    comment_ratio = (record.comments / max(record.views, 1)) * 100.0
    comment_score = min((comment_ratio / 2.0) * 100.0, 100.0)
    
    # 5 & 6. Topic Relevance and Novelty (0 - 100 each)
    # Query the local LLM (or heuristic fallback)
    metadata_payload = {
        "title": record.title,
        "hashtags": record.hashtags,
        "views": record.views,
        "likes": record.likes,
        "comments": record.comments,
        "shares": record.shares,
        "publish_time": record.publish_time
    }
    
    llm_analysis = analyze_trend_metadata(metadata_payload)
    topic_score = llm_analysis.get("topic_match_score", 50.0)
    novelty_score = llm_analysis.get("novelty_score", 50.0)
    category = llm_analysis.get("category", "Other")
    
    # Apply weights to compute Final Score
    w = SCORING_WEIGHTS
    final_score = (
        (w["engagement"] * eng_score) +
        (w["velocity"] * velocity_score) +
        (w["views"] * views_score) +
        (w["comments"] * comment_score) +
        (w["topic"] * topic_score) +
        (w["novelty"] * novelty_score)
    )
    
    # Bound final score between 0 and 100
    final_score = min(max(final_score, 0.0), 100.0)
    
    breakdown = {
        "engagement_score": round(eng_score, 2),
        "velocity_score": round(velocity_score, 2),
        "views_score": round(views_score, 2),
        "comments_score": round(comment_score, 2),
        "topic_score": round(topic_score, 2),
        "novelty_score": round(novelty_score, 2),
        "category": category,
        "reasoning": llm_analysis.get("reasoning", "")
    }
    
    logger.info(f"Video viral score: {final_score:.2f} (Category: {category})")
    return round(final_score, 2), breakdown

def check_download_eligibility(score: float) -> bool:
    """Returns True if score matches or exceeds the gating threshold."""
    return score >= VIRAL_SCORE_THRESHOLD
