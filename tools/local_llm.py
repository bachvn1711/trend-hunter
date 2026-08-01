import json
import logging
import requests
from typing import Dict, Any
from config.settings import OLLAMA_API_URL, OLLAMA_TEXT_MODEL
from config.prompts import METADATA_ANALYSIS_PROMPT

logger = logging.getLogger("trend_hunter.local_llm")

def analyze_trend_metadata(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """
    Sends video metadata to local Ollama LLM to assess viral potential, category, topic match, and novelty.
    Falls back to deterministic rule-based analysis if Ollama is unavailable.
    """
    logger.info(f"Analyzing metadata for video '{metadata.get('title', '')[:30]}...' using Ollama ({OLLAMA_TEXT_MODEL})")
    
    # Try calling local Ollama API
    try:
        url = f"{OLLAMA_API_URL}/api/chat"
        payload = {
            "model": OLLAMA_TEXT_MODEL,
            "messages": [
                {"role": "system", "content": METADATA_ANALYSIS_PROMPT},
                {"role": "user", "content": json.dumps(metadata)}
            ],
            "options": {
                "temperature": 0.2
            },
            "format": "json",
            "stream": False
        }
        
        response = requests.post(url, json=payload, timeout=30.0)
        response.raise_for_status()
        
        result_json = response.json()
        content_str = result_json.get("message", {}).get("content", "").strip()
        
        analysis = json.loads(content_str)
        logger.info(f"Ollama metadata analysis success: {analysis}")
        
        # Verify keys exist, providing defaults if missing
        return {
            "topic_match_score": float(analysis.get("topic_match_score", 50.0)),
            "novelty_score": float(analysis.get("novelty_score", 50.0)),
            "category": str(analysis.get("category", "Other")),
            "reasoning": str(analysis.get("reasoning", "Analyzed via local LLM")),
            "llm_evaluated": True
        }
        
    except Exception as e:
        logger.warning(f"Ollama metadata analysis failed or timed out: {e}. Falling back to rule-based heuristics.")
        return rule_based_metadata_heuristic(metadata)

def rule_based_metadata_heuristic(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Rule-based heuristic fallback for metadata evaluation."""
    title = metadata.get("title", "").lower()
    hashtags = [h.lower() for h in metadata.get("hashtags", [])]
    
    # Simple Niche detection
    category = "Other"
    topic_match_score = 30.0  # Base score
    
    ai_keywords = ["ai", "artificial intelligence", "openai", "chatgpt", "midjourney", "sora", "claude", "llm", "deep learning"]
    business_keywords = ["business", "ecommerce", "side hustle", "shopify", "dropshipping", "startup", "revenue", "money"]
    marketing_keywords = ["marketing", "seo", "branding", "viral marketing", "advertising", "copywriting", "sales"]
    finance_keywords = ["finance", "investing", "stocks", "crypto", "bitcoin", "wealth", "trading"]
    tech_keywords = ["tech", "technology", "coding", "python", "software", "developer", "gadget", "apple", "hardware"]

    # Match AI
    if any(k in title for k in ai_keywords) or any(h in hashtags for h in ai_keywords):
        category = "AI"
        topic_match_score = 90.0
    # Match Business
    elif any(k in title for k in business_keywords) or any(h in hashtags for h in business_keywords):
        category = "Business"
        topic_match_score = 85.0
    # Match Marketing
    elif any(k in title for k in marketing_keywords) or any(h in hashtags for h in marketing_keywords):
        category = "Marketing"
        topic_match_score = 85.0
    # Match Finance
    elif any(k in title for k in finance_keywords) or any(h in hashtags for h in finance_keywords):
        category = "Finance"
        topic_match_score = 80.0
    # Match Tech
    elif any(k in title for k in tech_keywords) or any(h in hashtags for h in tech_keywords):
        category = "Technology"
        topic_match_score = 80.0
        
    # Calculate novelty score based on title characteristics (longer, more complex titles tend to be less template-like)
    novelty_score = 50.0
    if len(title) > 60:
        novelty_score += 15.0
    if "#" in title and len(hashtags) <= 3:
        # Fewer hashtags suggests more targeted, less spammy/templated content
        novelty_score += 10.0
    if len(hashtags) > 8:
        # Spamming hashtags reduces novelty/authenticity
        novelty_score -= 15.0
        
    return {
        "topic_match_score": min(max(topic_match_score, 0.0), 100.0),
        "novelty_score": min(max(novelty_score, 0.0), 100.0),
        "category": category,
        "reasoning": "Analyzed via rule-based keyword matching (Ollama offline).",
        "llm_evaluated": False
    }
