"""
agent/tech_workflow.py
----------------------
URL-first two-stage pipeline for the Technology category.

Stage 1 – Discovery & Selection (no downloads)
  - Multi-platform search with 6 focused queries.
  - URL normalisation and three-tier deduplication.
  - DeepSeek R1 1.5B via Hermes selects exactly 5 canonical URLs.
  - Strict validation with retry; heuristic fallback.

Stage 2 – Download by URL (shared downloader)
  - Each selected canonical_url is passed to download_video() one at a time.
  - Download history is checked before every attempt.
  - On failure the next backup candidate is tried.
  - A JSON metadata file is written for every successful download.
  - Exactly 5 successful downloads are required; never the same URL twice.
"""

import json
import logging
import os
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import List, Dict, Any, Optional

from config.settings import (
    DOWNLOAD_DIR,
    OUTPUT_DIR,
    MAX_RESULTS_PER_QUERY,
    MIN_TECH_CANDIDATES,
    TECH_DISCOVERY_QUERIES,
    DEFAULT_TECH_DOWNLOADS,
)
from database.db_manager import init_db, save_video_record
from database.models import VideoRecord
from tools.search_tiktok import search_tiktok
from tools.search_douyin import search_douyin
from tools.search_facebook import search_facebook_reels
from tools.downloader import download_video
from tools.url_normalizer import normalize_url, extract_video_id, normalize_title_creator
from tools.download_history import is_already_downloaded, mark_downloaded
from tools.hermes_selector import select_videos_via_hermes

logger = logging.getLogger("trend_hunter.tech_workflow")

# ── Helpers ───────────────────────────────────────────────────────────────────

def _search_one(search_func, query: str, max_results: int, platform: str) -> List[VideoRecord]:
    """Runs a single platform search with one retry on failure."""
    for attempt in range(1, 3):
        try:
            return search_func(query, max_results)
        except Exception as exc:
            if attempt == 1:
                logger.warning(f"[{platform.upper()}] Search attempt 1 failed: {exc}. Retrying…")
            else:
                logger.error(f"[{platform.upper()}] Both search attempts failed: {exc}")
                return []
    return []


def _deduplicate(candidates: List[VideoRecord]) -> List[VideoRecord]:
    """
    Three-tier deduplication:
    1. Canonical URL (exact match)
    2. Platform video ID (if available)
    3. Normalised title+creator similarity > 85 %
    """
    unique: List[VideoRecord] = []
    seen_urls: set = set()
    seen_ids: set = set()

    for rec in candidates:
        c_url = rec.canonical_url or ""
        v_id = rec.video_id or ""

        # Tier 1 – canonical URL
        if c_url and c_url in seen_urls:
            continue

        # Tier 2 – video ID
        if v_id and v_id in seen_ids:
            continue

        # Tier 3 – normalised title + creator similarity
        norm = normalize_title_creator(rec.title, rec.creator)
        is_dup = False
        for existing in unique:
            existing_norm = normalize_title_creator(existing.title, existing.creator)
            if SequenceMatcher(None, norm, existing_norm).ratio() > 0.85:
                is_dup = True
                break
        if is_dup:
            continue

        if c_url:
            seen_urls.add(c_url)
        if v_id:
            seen_ids.add(v_id)
        unique.append(rec)

    logger.info(
        f"Deduplication: {len(candidates)} raw → {len(unique)} unique candidates."
    )
    return unique


def _record_to_dict(rec: VideoRecord) -> Dict[str, Any]:
    """Converts a VideoRecord to a plain dict for the selector."""
    return {
        "canonical_url": rec.canonical_url or rec.url,
        "url": rec.url,
        "video_id": rec.video_id,
        "platform": rec.platform,
        "title": rec.title,
        "creator": rec.creator,
        "views": rec.views,
        "likes": rec.likes,
        "comments": rec.comments,
        "shares": rec.shares,
        "engagement_rate": rec.engagement_rate,
        "publish_time": rec.publish_time,
        "viral_score": rec.viral_score,
    }


def _write_metadata_file(
    selected: Dict[str, Any],
    rec: VideoRecord,
    local_path: str,
    timestamp: str,
) -> str:
    """Writes the JSON metadata file alongside the downloaded video."""
    video_id = selected.get("video_id") or rec.video_id or Path(local_path).stem
    json_path = DOWNLOAD_DIR / f"{video_id}.json"

    metadata = {
        "original_url": rec.url,
        "canonical_url": selected.get("canonical_url") or rec.canonical_url or rec.url,
        "video_id": video_id,
        "platform": rec.platform,
        "title": selected.get("title") or rec.title,
        "creator": selected.get("creator") or rec.creator,
        "subcategory": selected.get("subcategory", "technology"),
        "trend_score": selected.get("trend_score", 0),
        "selection_reason": selected.get("selection_reason", ""),
        "publish_time": rec.publish_time,
        "views": rec.views,
        "likes": rec.likes,
        "comments": rec.comments,
        "shares": rec.shares,
        "analysis_timestamp": timestamp,
        "status": "downloaded",
        "local_path": str(Path(local_path).resolve()),
    }

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)

    return str(json_path)


# ── Main workflow ─────────────────────────────────────────────────────────────

def run_tech_workflow(target_downloads: int = None) -> Dict[str, Any]:
    """
    Two-stage Technology video pipeline.

    Returns a summary dict compatible with the rest of the application.
    """
    if target_downloads is None:
        target_downloads = DEFAULT_TECH_DOWNLOADS

    logger.info(
        f"[TECH] Starting URL-first pipeline (target={target_downloads} downloads)."
    )
    init_db()

    errors_logged: List[Dict[str, str]] = []
    timestamp = datetime.now(timezone.utc).isoformat()

    # ── STAGE 1a: DISCOVERY ───────────────────────────────────────────────────
    platforms = {
        "tiktok": search_tiktok,
        "douyin": search_douyin,
        "facebook": search_facebook_reels,
    }

    raw_candidates: List[VideoRecord] = []
    raw_count = 0

    for query in TECH_DISCOVERY_QUERIES:
        for platform_name, search_func in platforms.items():
            results = _search_one(search_func, query, MAX_RESULTS_PER_QUERY, platform_name)
            if not results:
                errors_logged.append({
                    "platform": platform_name,
                    "error_message": f"No results for query '{query}'",
                })
            raw_count += len(results)
            raw_candidates.extend(results)

    logger.info(f"[TECH] Raw discovery: {raw_count} records from {len(TECH_DISCOVERY_QUERIES)} queries.")

    # ── STAGE 1b: NORMALISE + DEDUPLICATE ─────────────────────────────────────
    for rec in raw_candidates:
        rec.canonical_url = normalize_url(rec.url)
        rec.video_id = rec.video_id or extract_video_id(rec.url)

    unique_candidates = _deduplicate(raw_candidates)

    if len(unique_candidates) < MIN_TECH_CANDIDATES:
        logger.warning(
            f"[TECH] Only {len(unique_candidates)} unique candidates found "
            f"(minimum desired: {MIN_TECH_CANDIDATES}). Proceeding anyway."
        )
    else:
        logger.info(
            f"[TECH] {len(unique_candidates)} unique candidates "
            f"(≥ {MIN_TECH_CANDIDATES} requirement met). ✓"
        )

    # Persist candidates as metadata_only so we have a record
    for rec in unique_candidates:
        rec.category = "Technology"
        rec.status = "metadata_only"
        save_video_record(rec)

    # ── STAGE 1c: LLM SELECTION ───────────────────────────────────────────────
    candidate_dicts = [_record_to_dict(r) for r in unique_candidates]
    from config.settings import HERMES_RETRY_LIMIT
    selections = select_videos_via_hermes(
        candidates=candidate_dicts,
        target_count=target_downloads,
        retry_limit=HERMES_RETRY_LIMIT,
    )

    logger.info(f"[TECH] LLM selected {len(selections)} URLs for download.")

    # Build a canonical_url → VideoRecord lookup for Stage 2
    url_to_record: Dict[str, VideoRecord] = {}
    for rec in unique_candidates:
        key = rec.canonical_url or rec.url
        url_to_record[key] = rec

    # Build download_queue (LLM-selected) + backup_queue (remaining, by engagement)
    selected_urls = {s["canonical_url"] for s in selections}
    backup_candidates = sorted(
        [r for r in unique_candidates if (r.canonical_url or r.url) not in selected_urls],
        key=lambda r: r.engagement_rate * (r.views or 0),
        reverse=True,
    )
    backup_dicts = [_record_to_dict(r) for r in backup_candidates]

    # ── STAGE 2: DOWNLOAD ─────────────────────────────────────────────────────
    downloaded_items: List[Dict[str, Any]] = []
    downloaded_count = 0

    all_targets = list(selections) + [
        {
            "canonical_url": d["canonical_url"],
            "video_id": d.get("video_id"),
            "title": d.get("title", ""),
            "creator": d.get("creator", ""),
            "subcategory": "technology",
            "trend_score": 0,
            "selection_reason": "Backup candidate.",
        }
        for d in backup_dicts
    ]

    for selected in all_targets:
        if downloaded_count >= target_downloads:
            break

        canonical_url = selected.get("canonical_url", "")
        video_id = selected.get("video_id")

        if not canonical_url:
            continue

        # Check download history
        if is_already_downloaded(canonical_url, video_id):
            logger.info(f"[TECH] [SKIP] Already downloaded: {canonical_url}")
            continue

        rec = url_to_record.get(canonical_url)
        if rec is None:
            # Build a minimal record for a backup candidate we may not have
            rec = VideoRecord(
                platform="unknown",
                url=canonical_url,
                canonical_url=canonical_url,
                video_id=video_id,
                creator=selected.get("creator", "unknown"),
                title=selected.get("title", ""),
                publish_time=timestamp,
            )

        logger.info(f"[TECH] Downloading #{downloaded_count+1}/{target_downloads}: {canonical_url}")

        try:
            result = download_video(canonical_url, str(DOWNLOAD_DIR))
        except Exception as exc:
            logger.error(f"[TECH] download_video raised an exception for {canonical_url}: {exc}")
            result = {"status": "failed", "error_message": str(exc)}

        if result.get("status") != "success":
            err_msg = result.get("error_message", "unknown error")
            logger.error(f"[TECH] [FAILED] {canonical_url}: {err_msg}")
            errors_logged.append({
                "platform": rec.platform,
                "error_message": f"Download failed for {canonical_url}: {err_msg}",
            })
            rec.status = "download_failed"
            save_video_record(rec)
            continue

        local_path = result["local_path"]

        # Enrich record from download metadata
        dl_meta = result.get("metadata", {})
        if dl_meta:
            rec.creator = dl_meta.get("creator") or rec.creator
            rec.title = dl_meta.get("title") or rec.title
            rec.views = dl_meta.get("views") or rec.views
            rec.likes = dl_meta.get("likes") or rec.likes
            rec.comments = dl_meta.get("comments") or rec.comments
            rec.shares = dl_meta.get("shares") or rec.shares

        rec.subcategory = selected.get("subcategory", "technology")
        rec.ai_trend_score = selected.get("trend_score", 0)
        rec.local_path = local_path

        # Write metadata JSON file
        try:
            json_path = _write_metadata_file(selected, rec, local_path, timestamp)
        except Exception as exc:
            logger.warning(f"[TECH] Could not write metadata JSON: {exc}")
            json_path = ""

        # Persist history
        mark_downloaded(canonical_url, video_id, local_path, record=rec)

        downloaded_items.append({
            "url": rec.url,
            "canonical_url": canonical_url,
            "video_id": video_id,
            "score": float(selected.get("trend_score", 0)),
            "category": selected.get("subcategory", "technology"),
            "local_path": local_path,
            "metadata_json_path": json_path,
            "summary": selected.get("selection_reason", ""),
            "title": selected.get("title") or rec.title,
        })
        downloaded_count += 1
        logger.info(
            f"[TECH] ✓ Downloaded #{downloaded_count}/{target_downloads}: {canonical_url}"
        )

    # ── SUMMARY ───────────────────────────────────────────────────────────────
    status = "SUCCESS" if not errors_logged else "PARTIAL_SUCCESS"
    if downloaded_count < target_downloads:
        status = "PARTIAL_SUCCESS"
        logger.warning(
            f"[TECH] Only {downloaded_count}/{target_downloads} videos downloaded. "
            "Candidate pool may be exhausted."
        )

    summary = {
        "execution_status": status,
        "total_discovered": raw_count,
        "unique_candidates": len(unique_candidates),
        "llm_selected": len(selections),
        "downloaded_count": downloaded_count,
        "downloaded_items": downloaded_items,
        "errors_logged": errors_logged,
    }

    # Write per-run JSON report
    today_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = OUTPUT_DIR / f"summary_tech_{today_str}.json"
    try:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        logger.info(f"[TECH] Report saved to {report_path}")
    except Exception as exc:
        logger.error(f"[TECH] Failed to write summary report: {exc}")

    return summary
