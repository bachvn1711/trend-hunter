import json
import logging
import requests
from typing import Dict, Any, Optional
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
    tech_keywords = ["tech", "technology", "coding", "python", "software", "developer", "gadget", "apple", "hardware", "desksetup", "techreels", "数码", "黑科技", "科技", "测评"]
    decor_keywords = ["decor", "home decor", "diy decor", "room decor", "interior", "furniture", "makeover", "design", "styling", "renovation", "living room", "bedroom", "workspace", "aesthetic"]

    # Match Tech
    if any(k in title for k in tech_keywords) or any(h in hashtags for h in tech_keywords):
        category = "Technology"
        topic_match_score = 95.0
    # Match AI
    elif any(k in title for k in ai_keywords) or any(h in hashtags for h in ai_keywords):
        category = "AI"
        topic_match_score = 90.0
    # Match Decor
    elif any(k in title for k in decor_keywords) or any(h in hashtags for h in decor_keywords):
        category = "Decor"
        topic_match_score = 95.0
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

def query_hermes_llm(prompt: str, system_prompt: str = None, timeout: float = None) -> str:
    """
    Sends a text generation prompt to the Hermes endpoint using the configured model.
    Supports retries, handles rate limits, model failures, and timeouts.
    """
    from config.settings import HERMES_ENDPOINT, HERMES_MODEL, HERMES_TIMEOUT, HERMES_RETRY_LIMIT
    
    endpoint = HERMES_ENDPOINT.rstrip('/')
    is_openai_style = "/v1" in endpoint
    
    if is_openai_style:
        url = f"{endpoint}/chat/completions"
        payload = {
            "model": HERMES_MODEL,
            "messages": [],
            "temperature": 0.2
        }
        if system_prompt:
            payload["messages"].append({"role": "system", "content": system_prompt})
        payload["messages"].append({"role": "user", "content": prompt})
    else:
        # Default to Ollama style /api/chat
        url = f"{endpoint}/api/chat"
        payload = {
            "model": HERMES_MODEL,
            "messages": [],
            "options": {
                "temperature": 0.2
            },
            "stream": False
        }
        if system_prompt:
            payload["messages"].append({"role": "system", "content": system_prompt})
        payload["messages"].append({"role": "user", "content": prompt})
        
    timeout_val = timeout if timeout is not None else HERMES_TIMEOUT
    retries = 0
    last_error = None
    
    while retries < HERMES_RETRY_LIMIT:
        try:
            logger.info(f"Sending prompt to Hermes endpoint: {url} using model: {HERMES_MODEL} (Attempt {retries+1}/{HERMES_RETRY_LIMIT})")
            response = requests.post(url, json=payload, timeout=timeout_val)
            response.raise_for_status()
            
            res_json = response.json()
            if is_openai_style:
                content = res_json.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
            else:
                content = res_json.get("message", {}).get("content", "").strip()
                
            if not content:
                raise Exception("Empty response received from Hermes model.")
                
            return content
        except Exception as e:
            retries += 1
            last_error = e
            logger.warning(f"Hermes query attempt {retries} failed: {e}")
            if retries < HERMES_RETRY_LIMIT:
                import time
                time.sleep(2.0 ** retries) # Exponential backoff
                
    raise Exception(f"All Hermes model query attempts failed. Last error: {last_error}")

def clean_and_parse_deepseek_json(raw_response: str) -> Dict[str, Any]:
    """Strips thinking tags and extracts the JSON block from the model response."""
    text = raw_response.strip()
    
    # 1. Strip <thought>...</thought> block
    if "<thought>" in text:
        try:
            parts = text.split("</thought>", 1)
            if len(parts) > 1:
                text = parts[1].strip()
        except Exception:
            pass
            
    # 2. Extract JSON substring if surrounded by markdown code blocks
    if "```json" in text:
        try:
            text = text.split("```json", 1)[1].split("```", 1)[0].strip()
        except Exception:
            pass
    elif "```" in text:
        try:
            text = text.split("```", 1)[1].split("```", 1)[0].strip()
        except Exception:
            pass
            
    # 3. Locate the first '{' and last '}'
    start_idx = text.find("{")
    end_idx = text.rfind("}")
    if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
        text = text[start_idx:end_idx+1]
        
    return json.loads(text)

def validate_tech_analysis_schema(data: Dict[str, Any]) -> Dict[str, Any]:
    """Validates the parsed JSON against the TechTrendAnalysis schema rules."""
    summary = str(data.get("summary") or "No summary provided by model.")
    
    subcategory = str(data.get("detected_subcategory") or "Other")
    if subcategory not in ["Funny Technology", "Smart Technology", "Other"]:
        subcategory = "Other"
        
    try:
        trend_score = int(data.get("trend_score", 50))
    except (ValueError, TypeError):
        trend_score = 50
    trend_score = max(0, min(100, trend_score))
    
    reasons = data.get("trending_reasons")
    if not isinstance(reasons, list):
        reasons = [str(reasons)] if reasons else ["No specific trend reasons provided."]
    else:
        reasons = [str(r) for r in reasons if r]
        
    topics = data.get("topics_and_keywords")
    if not isinstance(topics, list):
        topics = [str(topics)] if topics else ["technology"]
    else:
        topics = [str(t) for t in topics if t]
        
    action = str(data.get("recommended_action") or "skip").lower()
    if action not in ["download", "skip"]:
        action = "skip"
        
    return {
        "summary": summary,
        "detected_subcategory": subcategory,
        "trend_score": trend_score,
        "trending_reasons": reasons,
        "topics_and_keywords": topics,
        "recommended_action": action
    }

def get_tech_analysis_fallback(metadata: Dict[str, Any], transcript: Optional[str] = None) -> Dict[str, Any]:
    """Generates a rule-based fallback for technology video trend analysis if the model fails."""
    title = metadata.get("title", "")
    desc = metadata.get("description", "")
    text_content = (title + " " + desc + " " + (transcript or "")).lower()
    
    funny_keywords = ["funny", "hilarious", "joke", "meme", "laugh", "fail", "prank", "comedy", "lol"]
    smart_keywords = ["smart", "gadget", "cool", "useful", "amazing", "future", "utility", "tool", "productivity", "clean", "minimalist"]
    
    subcategory = "Other"
    if any(k in text_content for k in funny_keywords):
        subcategory = "Funny Technology"
    elif any(k in text_content for k in smart_keywords):
        subcategory = "Smart Technology"
        
    score = 50.0
    views = metadata.get("views") or 0
    likes = metadata.get("likes") or 0
    comments = metadata.get("comments") or 0
    if views > 100000:
        score += 15
    if likes > 5000:
        score += 10
    if comments > 200:
        score += 5
    score = int(min(100, max(0, score)))
    
    action = "download" if score >= 70 else "skip"
    
    return {
        "summary": f"Fallback analysis for video: {title[:50]}",
        "detected_subcategory": subcategory,
        "trend_score": score,
        "trending_reasons": ["High views and engagement metrics", "Fallback heuristic matched technology keywords"],
        "topics_and_keywords": ["tech", subcategory.lower().replace(" ", "_")],
        "recommended_action": action
    }

def analyze_tech_trend(metadata: Dict[str, Any], transcript: Optional[str] = None) -> Dict[str, Any]:
    """
    Uses the DeepSeek R1 model via the Hermes integration to perform structured technology trend analysis.
    """
    from config.prompts import DEEPSEEK_TECH_ANALYSIS_PROMPT
    
    # Prepare prompt inputs
    prompt_data = {
        "title": metadata.get("title") or "",
        "description": metadata.get("description") or "",
        "creator": metadata.get("creator") or "unknown",
        "views": metadata.get("views") or 0,
        "likes": metadata.get("likes") or 0,
        "comments": metadata.get("comments") or 0,
        "shares": metadata.get("shares") or 0,
        "publish_time": metadata.get("publish_time") or "",
        "duration": metadata.get("duration") or 0,
        "transcript": transcript or "Transcript not available."
    }
    
    prompt = DEEPSEEK_TECH_ANALYSIS_PROMPT.format(metadata_json=json.dumps(prompt_data, ensure_ascii=False, indent=2))
    
    try:
        raw_response = query_hermes_llm(prompt=prompt)
        
        # Parse and validate the response
        parsed_json = clean_and_parse_deepseek_json(raw_response)
        validated = validate_tech_analysis_schema(parsed_json)
        return validated
        
    except Exception as e:
        logger.error(f"Failed to perform DeepSeek tech analysis: {e}. Falling back to default heuristic.")
        return get_tech_analysis_fallback(metadata, transcript)

