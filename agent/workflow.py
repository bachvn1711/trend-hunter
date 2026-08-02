import json
import logging
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import List, Dict, Any

from config.settings import SEARCH_QUERIES, MAX_RESULTS_PER_QUERY, DOWNLOAD_DIR, OUTPUT_DIR, DEFAULT_TARGET_DOWNLOADS
from database.db_manager import init_db, save_video_record
from database.models import VideoRecord
from tools.search_tiktok import search_tiktok
from tools.search_douyin import search_douyin
from tools.search_facebook import search_facebook_reels
from tools.downloader import download_video
from tools.transcriber import transcribe_video
from tools.vision_local import analyze_video_vision
from tools.local_llm import analyze_tech_trend
from agent.scoring import calculate_viral_score

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(OUTPUT_DIR / "execution.log", encoding="utf-8")
    ]
)
logger = logging.getLogger("trend_hunter.workflow")
error_logger = logging.getLogger("trend_hunter.errors")

# Configure a separate handler for errors.log
err_handler = logging.FileHandler(OUTPUT_DIR / "errors.log", encoding="utf-8")
err_handler.setLevel(logging.ERROR)
err_handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(name)s: %(message)s'))
error_logger.addHandler(err_handler)

def calculate_string_similarity(s1: str, s2: str) -> float:
    """Returns the similarity ratio between two strings."""
    if not s1 or not s2:
        return 0.0
    return SequenceMatcher(None, s1, s2).ratio()

def deduplicate_candidates(candidates: List[VideoRecord]) -> List[VideoRecord]:
    """
    Deduplicates list of candidates based on:
    1. Identical url
    2. Identical creator AND identical title
    3. Captions/titles with >85% string similarity
    """
    logger.info(f"Starting deduplication of {len(candidates)} raw candidates...")
    unique_candidates: List[VideoRecord] = []
    
    for candidate in candidates:
        # 1. Identical url
        if any(c.url == candidate.url for c in unique_candidates):
            continue
            
        # 2. Identical creator AND identical title
        if any(c.creator == candidate.creator and c.title == candidate.title for c in unique_candidates):
            continue
            
        # 3. Captions with >85% string similarity
        is_duplicate_caption = False
        if candidate.title:
            for c in unique_candidates:
                if c.title and calculate_string_similarity(c.title, candidate.title) > 0.85:
                    is_duplicate_caption = True
                    break
        if is_duplicate_caption:
            continue
            
        unique_candidates.append(candidate)
        
    logger.info(f"Deduplication completed. Remaining unique candidates: {len(unique_candidates)}")
    return unique_candidates

def run_platform_search_with_retry(search_func, query: str, max_results: int, platform: str) -> List[VideoRecord]:
    """
    Invokes search_func with retry EXACTLY ONCE if it fails.
    If both attempts fail, raises the exception to be handled by the caller.
    """
    try:
        logger.info(f"Running search for platform '{platform}'...")
        return search_func(query, max_results)
    except Exception as first_error:
        logger.warning(f"First search attempt failed on {platform}: {first_error}. Retrying EXACTLY ONCE...")
        try:
            return search_func(query, max_results)
        except Exception as retry_error:
            logger.error(f"Retry attempt also failed on {platform}: {retry_error}")
            raise retry_error

def generate_category_queries(category: str) -> List[str]:
    """
    Generates search query keywords based on the requested category.
    Uses local Ollama LLM if available, falling back to template heuristics.
    """
    if not category:
        return SEARCH_QUERIES
        
    logger.info(f"Generating search queries for category '{category}' using local LLM...")
    try:
        from config.settings import OLLAMA_API_URL, OLLAMA_TEXT_MODEL
        import requests
        
        url = f"{OLLAMA_API_URL}/api/chat"
        prompt = (
            f"Generate exactly 3 short search queries or hashtags to find trending, viral short-form videos "
            f"about the niche: '{category}'. They should be suitable for typing in a TikTok/Douyin search bar. "
            f"Respond ONLY with a valid JSON array of strings, for example: [\"query1\", \"query2\", \"query3\"]. "
            f"Do not include markdown code block formatting or any extra text."
        )
        payload = {
            "model": OLLAMA_TEXT_MODEL,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "options": {"temperature": 0.3},
            "format": "json",
            "stream": False
        }
        # Short timeout to avoid blocking the user flow too long
        response = requests.post(url, json=payload, timeout=10.0)
        response.raise_for_status()
        content = response.json().get("message", {}).get("content", "").strip()
        queries = json.loads(content)
        if isinstance(queries, list) and len(queries) > 0:
            logger.info(f"Generated queries from local LLM: {queries}")
            return [str(q) for q in queries[:3]]
    except Exception as e:
        logger.warning(f"Failed to generate queries with Ollama: {e}. Falling back to default heuristics.")
        
    # Heuristic fallback if LLM is offline or fails
    return [
        f"Viral {category}",
        f"{category} Trends",
        f"{category} Hack"
    ]

def run_workflow_cycle(category: str = None, target_downloads: int = None) -> Dict[str, Any]:
    """
    Runs a full automated search-to-download and analyze workflow cycle.
    - category: Custom search category (e.g. "AI", "Cooking"). If None, uses default settings search list.
    - target_downloads: Try to download exactly this many videos (stops once goal is reached).
    """
    if target_downloads is None:
        target_downloads = DEFAULT_TARGET_DOWNLOADS
        
    logger.info(f"Initializing TrendHunter workflow cycle (Category: '{category or 'Default Settings'}', Target Downloads: {target_downloads})...")
    
    # Initialize DB
    init_db()
    
    # Generate search queries based on category
    queries_to_run = generate_category_queries(category)
    logger.info(f"Target queries for this execution cycle: {queries_to_run}")
    
    raw_discovered_count = 0
    candidates_pool: List[VideoRecord] = []
    errors_logged: List[Dict[str, str]] = []
    
    # Platform mapping
    platforms = {
        "tiktok": search_tiktok,
        "douyin": search_douyin,
        "facebook": search_facebook_reels
    }
    
    # STEP 1: MULTI-PLATFORM DISCOVERY
    for query in queries_to_run:
        for platform_name, search_func in platforms.items():
            try:
                results = run_platform_search_with_retry(
                    search_func, query, MAX_RESULTS_PER_QUERY, platform_name
                )
                raw_discovered_count += len(results)
                candidates_pool.extend(results)
            except Exception as e:
                err_msg = f"Search failed for query '{query}': {str(e)}"
                error_logger.error(f"[{platform_name.upper()}] {err_msg}")
                errors_logged.append({
                    "platform": platform_name,
                    "error_message": err_msg
                })
                continue

    # STEP 2: METADATA NORMALIZATION & DEDUPLICATION
    unique_candidates = deduplicate_candidates(candidates_pool)
    
    # STEP 3: SCORE ALL CANDIDATES AND SORT BY SCORE DESCENDING
    scored_candidates = []
    for record in unique_candidates:
        viral_score, breakdown = calculate_viral_score(record)
        record.viral_score = viral_score
        record.category = breakdown["category"]
        scored_candidates.append(record)
        
    # Sort candidates by viral score in descending order (highest viral potential first)
    scored_candidates.sort(key=lambda x: x.viral_score if x.viral_score is not None else 0.0, reverse=True)
    
    # STEP 4: TARGET-DRIVEN DOWNLOAD & ANALYSIS LOOP
    downloaded_items = []
    downloaded_count = 0
    
    for record in scored_candidates:
        # If we have reached our target number of successful downloads, save the rest as metadata_only
        if downloaded_count >= target_downloads:
            logger.info(f"Target of {target_downloads} downloads reached. Video {record.url} (Score: {record.viral_score}) saved as metadata-only.")
            record.status = "metadata_only"
            save_video_record(record)
            continue
            
        # Attempt to process and download
        logger.info(f"Processing candidate {record.url} (Score: {record.viral_score}, Niche: {record.category}) to meet download target...")
        
        # Step 4a: Download Video
        download_res = download_video(record.url, str(DOWNLOAD_DIR))
        if download_res.get("status") == "success":
            local_path = download_res["local_path"]
            record.local_path = local_path
            record.status = "fully_processed"
            
            # Step 4b: Transcribe Video
            transcript = transcribe_video(local_path)
            record.transcript = transcript
            
            # Step 4c: Vision Analyze Video
            vision_analysis = analyze_video_vision(local_path)
            record.hook_analysis = vision_analysis.get("hook_analysis")
            record.visual_style = vision_analysis.get("visual_style")
            record.pacing = vision_analysis.get("pacing")
            
            # Save database record with fully_processed details
            db_saved = save_video_record(record)
            if db_saved:
                downloaded_items.append({
                    "url": record.url,
                    "score": record.viral_score,
                    "category": record.category,
                    "local_path": local_path,
                    "hook_analysis": record.hook_analysis,
                    "transcript": transcript
                })
                downloaded_count += 1
                logger.info(f"[SUCCESS] Downloaded and fully processed video #{downloaded_count}/{target_downloads}: {record.url}")
        else:
            logger.error(f"[FAILED] Failed to download video {record.url}. Status: download_failed. Trying next candidate...")
            record.status = "download_failed"
            save_video_record(record)

    # Determine execution status
    status = "SUCCESS"
    if errors_logged:
        status = "PARTIAL_SUCCESS"
        
    summary = {
        "execution_status": status,
        "total_discovered": raw_discovered_count,
        "unique_candidates": len(scored_candidates),
        "downloaded_count": len(downloaded_items),
        "downloaded_items": downloaded_items,
        "errors_logged": errors_logged
    }
    
    # Save Report summary
    today_str = datetime.now().strftime("%Y%m%d")
    report_file = OUTPUT_DIR / f"summary_{today_str}.json"
    try:
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        logger.info(f"Saved run summary report to {report_file}")
    except Exception as re:
        logger.error(f"Failed to write summary report file: {re}")
        
    return summary

def run_url_list_workflow(url_file_path: str) -> Dict[str, Any]:
    """
    Reads a list of URLs from url_file_path, downloads each, transcribes,
    analyzes, scores, and updates the SQLite database.
    """
    logger.info(f"Starting URL list download and analysis cycle for file: {url_file_path}...")
    init_db()
    
    path = Path(url_file_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"URL list file not found at: {url_file_path}")
        
    with open(path, "r", encoding="utf-8") as f:
        urls = [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]
        
    logger.info(f"Found {len(urls)} URLs to process.")
    
    downloaded_items = []
    errors_logged = []
    
    for url in urls:
        logger.info(f"Processing URL: {url}...")
        try:
            # Determine platform
            url_lower = url.lower()
            if "tiktok.com" in url_lower:
                platform = "tiktok"
            elif "douyin.com" in url_lower:
                platform = "douyin"
            elif "facebook.com" in url_lower or "fb.watch" in url_lower:
                platform = "facebook"
            else:
                platform = "other"
                
            # Step 1: Download Video
            download_res = download_video(url, str(DOWNLOAD_DIR))
            if download_res.get("status") != "success":
                raise Exception(download_res.get("error_message") or "Download failed")
                
            local_path = download_res["local_path"]
            metadata = download_res.get("metadata") or {}
            
            # Extract hashtags from title
            title = metadata.get("title", "")
            hashtags = [word.strip("#") for word in title.split() if word.startswith("#")]
            
            # Format publish time from upload_date (YYYYMMDD to ISO)
            upload_date = metadata.get("upload_date", "")
            publish_time = datetime.utcnow().isoformat() + "Z"
            if upload_date and len(upload_date) == 8:
                try:
                    publish_time = datetime.strptime(upload_date, "%Y%m%d").isoformat() + "Z"
                except Exception:
                    pass
            
            # Calculate engagement rate
            views = metadata.get("views") or 0
            likes = metadata.get("likes") or 0
            comments = metadata.get("comments") or 0
            shares = metadata.get("shares") or 0
            engagement_rate = 0.0
            if views > 0:
                engagement_rate = ((likes + comments + shares) / views) * 100
                
            # Create a VideoRecord
            record = VideoRecord(
                platform=platform,
                url=url,
                creator=metadata.get("creator") or "unknown_creator",
                title=title,
                hashtags=hashtags,
                views=views,
                likes=likes,
                comments=comments,
                shares=shares,
                publish_time=publish_time,
                engagement_rate=engagement_rate,
                status="fully_processed",
                local_path=local_path
            )
            
            # Step 2: Transcribe Video
            transcript = transcribe_video(local_path)
            record.transcript = transcript
            
            # Step 3: Vision Analyze Video
            vision_analysis = analyze_video_vision(local_path)
            record.hook_analysis = vision_analysis.get("hook_analysis")
            record.visual_style = vision_analysis.get("visual_style")
            record.pacing = vision_analysis.get("pacing")
            
            # Step 4: Calculate final score and breakdown
            viral_score, breakdown = calculate_viral_score(record)
            record.viral_score = viral_score
            record.category = breakdown["category"]
            
            # Save to database
            save_video_record(record)
            
            downloaded_items.append({
                "url": record.url,
                "score": record.viral_score,
                "category": record.category,
                "local_path": local_path,
                "hook_analysis": record.hook_analysis,
                "transcript": transcript
            })
            logger.info(f"[SUCCESS] Successfully processed URL: {url} -> Score: {viral_score}")
            
        except Exception as e:
            err_msg = f"Failed to process URL {url}: {str(e)}"
            logger.error(err_msg)
            errors_logged.append({
                "platform": "url_download",
                "error_message": err_msg
            })
            
    summary = {
        "execution_status": "SUCCESS" if not errors_logged else "PARTIAL_SUCCESS",
        "total_discovered": len(urls),
        "unique_candidates": len(urls),
        "downloaded_count": len(downloaded_items),
        "downloaded_items": downloaded_items,
        "errors_logged": errors_logged
    }
    
    # Save Report summary
    today_str = datetime.now().strftime("%Y%m%d")
    report_file = OUTPUT_DIR / f"summary_urls_{today_str}.json"
    try:
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        logger.info(f"Saved run summary report to {report_file}")
    except Exception as re:
        logger.error(f"Failed to write summary report file: {re}")
        
    return summary

def run_tech_workflow(target_downloads: int = None) -> Dict[str, Any]:
    """
    Runs an AI-powered search, analysis, and download cycle specifically for the Technology category.
    Uses DeepSeek R1 via Hermes to evaluate candidates and download exactly 5 eligible videos.
    """
    import os
    from config.settings import DEFAULT_TECH_DOWNLOADS
    if target_downloads is None:
        target_downloads = DEFAULT_TECH_DOWNLOADS
        
    logger.info(f"Initializing AI-powered Technology workflow cycle (Target Downloads: {target_downloads})...")
    init_db()
    
    # Target subcategories Funny Technology and Smart Technology search queries
    queries_to_run = ["Funny Technology", "Smart Technology", "Technology trends"]
    logger.info(f"Target queries for Technology execution cycle: {queries_to_run}")
    
    raw_discovered_count = 0
    candidates_pool: List[VideoRecord] = []
    errors_logged: List[Dict[str, str]] = []
    
    platforms = {
        "tiktok": search_tiktok,
        "douyin": search_douyin,
        "facebook": search_facebook_reels
    }
    
    # STEP 1: MULTI-PLATFORM DISCOVERY
    for query in queries_to_run:
        for platform_name, search_func in platforms.items():
            try:
                results = run_platform_search_with_retry(
                    search_func, query, MAX_RESULTS_PER_QUERY, platform_name
                )
                raw_discovered_count += len(results)
                candidates_pool.extend(results)
            except Exception as e:
                err_msg = f"Search failed for query '{query}': {str(e)}"
                error_logger.error(f"[{platform_name.upper()}] {err_msg}")
                errors_logged.append({
                    "platform": platform_name,
                    "error_message": err_msg
                })
                continue

    # STEP 2: DEDUPLICATION
    unique_candidates = deduplicate_candidates(candidates_pool)
    
    # STEP 3: INITIAL HEURISTIC SCORING & SORT BY SCORE DESCENDING
    scored_candidates = []
    for record in unique_candidates:
        viral_score, breakdown = calculate_viral_score(record)
        record.viral_score = viral_score
        record.category = "Technology" # Force category
        scored_candidates.append(record)
        
    scored_candidates.sort(key=lambda x: x.viral_score if x.viral_score is not None else 0.0, reverse=True)
    
    # STEP 4: DOWNLOAD, TRANSCRIBE, AI-EVALUATE AND CONDITIONAL KEEP LOOP
    downloaded_items = []
    downloaded_count = 0
    
    for record in scored_candidates:
        if downloaded_count >= target_downloads:
            logger.info(f"Target of {target_downloads} downloads reached. Video {record.url} (Score: {record.viral_score}) saved as metadata-only.")
            record.status = "metadata_only"
            save_video_record(record)
            continue
            
        logger.info(f"Processing technology candidate: {record.url} (Initial Score: {record.viral_score})...")
        
        # Step 4a: Download Video
        download_res = download_video(record.url, str(DOWNLOAD_DIR))
        if download_res.get("status") != "success":
            logger.error(f"[FAILED] Failed to download video {record.url}. Trying next candidate...")
            record.status = "download_failed"
            save_video_record(record)
            continue
            
        local_path = download_res["local_path"]
        record.local_path = local_path
        
        # Step 4b: Transcribe Video
        transcript = transcribe_video(local_path)
        record.transcript = transcript
        
        # Step 4c: AI-powered Trend Analysis
        metadata = {
            "title": record.title,
            "description": record.title,
            "creator": record.creator,
            "views": record.views,
            "likes": record.likes,
            "comments": record.comments,
            "shares": record.shares,
            "publish_time": record.publish_time,
            "duration": 30 # standard placeholder
        }
        
        try:
            analysis = analyze_tech_trend(metadata, transcript)
            summary_text = analysis.get("summary", "")
            subcategory = analysis.get("detected_subcategory", "Other")
            trend_score = analysis.get("trend_score", 50)
            trending_reasons = analysis.get("trending_reasons", [])
            topics_and_keywords = analysis.get("topics_and_keywords", [])
            recommended_action = analysis.get("recommended_action", "skip")
            
            # Map Pydantic and db attributes
            record.subcategory = subcategory
            record.ai_summary = summary_text
            record.ai_trend_score = trend_score
            record.trending_reasons = trending_reasons
            record.topics_and_keywords = topics_and_keywords
            record.recommended_action = recommended_action
            record.viral_score = float(trend_score)
            
            logger.info(f"AI Decision for {record.url}: Action={recommended_action.upper()}, Score={trend_score}, Subcategory={subcategory}")
            
            if recommended_action == "download":
                # Save structured JSON file to disk alongside the downloaded video
                video_filename = os.path.splitext(os.path.basename(local_path))[0]
                json_path = DOWNLOAD_DIR / f"{video_filename}.json"
                
                metadata_file_output = {
                    "url": record.url,
                    "summary": summary_text,
                    "detected_subcategory": subcategory,
                    "trend_score": trend_score,
                    "trending_reasons": trending_reasons,
                    "topics_and_keywords": topics_and_keywords,
                    "recommended_action": recommended_action
                }
                
                with open(json_path, "w", encoding="utf-8") as f:
                    json.dump(metadata_file_output, f, indent=2, ensure_ascii=False)
                    
                record.status = "fully_processed"
                save_video_record(record)
                
                downloaded_items.append({
                    "url": record.url,
                    "score": float(trend_score),
                    "category": subcategory,
                    "local_path": local_path,
                    "metadata_json_path": str(json_path),
                    "summary": summary_text,
                    "transcript": transcript
                })
                downloaded_count += 1
                logger.info(f"[SUCCESS] AI-APPROVED & downloaded video #{downloaded_count}/{target_downloads}: {record.url}")
            else:
                # Skip video: delete local MP4 file to clean space
                try:
                    if os.path.exists(local_path):
                        os.remove(local_path)
                        logger.info(f"Safely removed skipped video file: {local_path}")
                except Exception as de:
                    logger.warning(f"Failed to delete skipped video file: {de}")
                    
                record.status = "skipped_by_ai"
                save_video_record(record)
                logger.info(f"[SKIPPED] AI rejected video: {record.url}")
                
        except Exception as ae:
            err_msg = f"AI analysis crashed for {record.url}: {str(ae)}"
            logger.error(err_msg)
            errors_logged.append({
                "platform": "ai_analysis",
                "error_message": err_msg
            })
            # Clean up local file on analysis crash to be safe
            try:
                if os.path.exists(local_path):
                    os.remove(local_path)
            except Exception:
                pass
            record.status = "skipped_by_ai"
            save_video_record(record)

    status = "SUCCESS"
    if errors_logged:
        status = "PARTIAL_SUCCESS"
        
    summary = {
        "execution_status": status,
        "total_discovered": raw_discovered_count,
        "unique_candidates": len(scored_candidates),
        "downloaded_count": len(downloaded_items),
        "downloaded_items": downloaded_items,
        "errors_logged": errors_logged
    }
    
    # Save Report summary
    today_str = datetime.now().strftime("%Y%m%d")
    report_file = OUTPUT_DIR / f"summary_tech_{today_str}.json"
    try:
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        logger.info(f"Saved run summary report to {report_file}")
    except Exception as re:
        logger.error(f"Failed to write summary report file: {re}")
        
    return summary


