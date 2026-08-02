"""
agent/tech_workflow.py
----------------------
Refactored URL-first two-stage verified pipeline for the Technology category.
Guarantees that index-based public URLs are never generated or passed to the downloader.
"""

import json
import logging
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import List, Dict, Any, Optional

from config.settings import (
    OUTPUT_DIR,
    MAX_RESULTS_PER_QUERY,
    MIN_TECH_CANDIDATES,
    TECH_DISCOVERY_QUERIES,
    DEFAULT_TECH_DOWNLOADS,
    HERMES_RETRY_LIMIT,
    APP_MODE,
)
from database.db_manager import init_db, save_video_record
from database.models import VideoRecord
from tools.search_tiktok import search_tiktok
from tools.search_douyin import search_douyin
from tools.search_facebook import search_facebook_reels
from tools.url_normalizer import normalize_url, extract_video_id, normalize_title_creator, generate_candidate_id
from tools.download_manager import DownloadManager, DownloadItem, AI_MODE
from tools.hermes_selector import select_videos_via_hermes

# New pipeline components
from agent.tech_models import VideoCandidate
from components.url_validator import resolve_and_validate_url
from components.metadata_probe import MetadataProbe

logger = logging.getLogger("trend_hunter.tech_workflow")


class CandidateValidationError(Exception):
    pass


# ── Helpers ───────────────────────────────────────────────────────────────────

def _search_one(search_func, query: str, max_results: int, platform: str) -> List[VideoRecord]:
    """Runs a platform search with retries."""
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


def _deduplicate(candidates: List[VideoCandidate]) -> List[VideoCandidate]:
    """Three-tier deduplication on VideoCandidate objects."""
    unique: List[VideoCandidate] = []
    seen_urls: set = set()
    seen_ids: set = set()

    for rec in candidates:
        c_url = rec.canonical_url or rec.source_url
        v_id = rec.platform_video_id or ""

        if c_url in seen_urls:
            continue
        if v_id and v_id in seen_ids:
            continue

        # Fuzzy title/creator comparison
        norm = normalize_title_creator(rec.title or "", rec.creator_name or "")
        is_dup = False
        for existing in unique:
            existing_norm = normalize_title_creator(existing.title or "", existing.creator_name or "")
            if SequenceMatcher(None, norm, existing_norm).ratio() > 0.85:
                is_dup = True
                break
        if is_dup:
            continue

        seen_urls.add(c_url)
        if v_id:
            seen_ids.add(v_id)
        unique.append(rec)

    return unique


# ── State Machine Logger ──────────────────────────────────────────────────────

def log_state_transition(candidate_id: str, from_state: str, to_state: str):
    logger.info(f"[STATE] Candidate {candidate_id}: {from_state} ➔ {to_state}")


# ── Main workflow ─────────────────────────────────────────────────────────────

def run_tech_workflow(target_downloads: int = None) -> Dict[str, Any]:
    if target_downloads is None:
        target_downloads = DEFAULT_TECH_DOWNLOADS

    logger.info(f"[TECH] Starting verified trend-video pipeline (Target: {target_downloads} downloads).")
    init_db()

    errors_logged: List[Dict[str, str]] = []
    rejected_items: List[Dict[str, Any]] = []
    timestamp = datetime.now(timezone.utc).isoformat()
    now_dt = datetime.now(timezone.utc)

    # ── STAGE 1a: DISCOVERY ───────────────────────────────────────────────────
    platforms = {
        "tiktok": search_tiktok,
        "douyin": search_douyin,
        "facebook": search_facebook_reels,
    }

    raw_candidates: List[VideoCandidate] = []
    raw_count = 0

    for query in TECH_DISCOVERY_QUERIES:
        for platform_name, search_func in platforms.items():
            results = _search_one(search_func, query, MAX_RESULTS_PER_QUERY, platform_name)
            raw_count += len(results)
            
            for r in results:
                # Basic validation
                try:
                    source_url = r.url
                    if not source_url:
                        raise CandidateValidationError("SOURCE_URL_MISSING")
                    
                    candidate_id = generate_candidate_id(platform_name, source_url)
                    
                    cand = VideoCandidate(
                        candidate_id=candidate_id,
                        platform=platform_name,
                        source_url=source_url,
                        discovered_at=now_dt,
                        title=r.title,
                        creator_name=r.creator,
                        views=r.views,
                        likes=r.likes,
                        comments=r.comments,
                        shares=r.shares,
                        published_at=now_dt,  # default
                        canonical_url=r.canonical_url,
                        platform_video_id=r.video_id
                    )
                    log_state_transition(candidate_id, "DISCOVERED", "COLLECTOR_VALIDATED")
                    raw_candidates.append(cand)
                except CandidateValidationError as cve:
                    rejected_items.append({
                        "candidate_id": "unknown",
                        "platform": platform_name,
                        "source_url": r.url if hasattr(r, "url") else "",
                        "stage": "DISCOVERY",
                        "reason_code": str(cve)
                    })

    # Deduplicate candidate objects
    unique_candidates = _deduplicate(raw_candidates)

    # Validate candidates syntactically BEFORE ranking with the LLM so that
    # only real, supported video URLs are ever sent to Hermes.
    validated_candidates = []
    for c in unique_candidates:
        val_res = resolve_and_validate_url(c.source_url)
        if not val_res.valid:
            log_state_transition(c.candidate_id, "COLLECTOR_VALIDATED", "REJECTED")
            rejected_items.append({
                "candidate_id": c.candidate_id,
                "platform": c.platform,
                "source_url": c.source_url,
                "stage": "URL_VALIDATION",
                "reason_code": val_res.reason_code or "URL_VALIDATION_FAILED"
            })
            continue
        validated_candidates.append(c)
    unique_candidates = validated_candidates

    # Sort/Score candidates deterministically -> transition to RANKED
    scored_candidates = []
    for c in unique_candidates:
        log_state_transition(c.candidate_id, "COLLECTOR_VALIDATED", "RANKED")
        scored_candidates.append(c)

    if len(scored_candidates) < 5:
        logger.error("[TECH] Insufficient real candidates discovered.")
        summary = {
            "mode": APP_MODE,
            "execution_status": "INSUFFICIENT_REAL_CANDIDATES",
            "input_count": raw_count,
            "valid_count": len(scored_candidates),
            "valid_unique_count": len(scored_candidates),
            "duplicate_count": raw_count - len(unique_candidates),
            "download_attempted_count": 0,
            "media_verified_count": 0,
            "download_failed_count": 0,
            "downloaded_count": 0,
            "downloaded_items": [],
            "failed_items": [],
            "skipped_items": [],
            "rejected_items": rejected_items,
            "errors_logged": errors_logged,
            "evidence": {
                "discovery_source": "platforms_api",
                "retrieved_at": timestamp,
                "excel_file": None,
                "worksheet": None
            }
        }
        # Write report
        today_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_path = OUTPUT_DIR / f"summary_tech_{today_str}.json"
        try:
            with open(report_path, "w", encoding="utf-8") as f:
                json.dump(summary, f, indent=2, ensure_ascii=False)
        except Exception:
            pass
        return summary

    if len(scored_candidates) < MIN_TECH_CANDIDATES:
        logger.warning(f"[TECH] Candidate pool size {len(scored_candidates)} is below {MIN_TECH_CANDIDATES}.")

    # Persist in DB (metadata_only)
    for c in scored_candidates:
        db_rec = VideoRecord(
            platform=c.platform,
            url=c.source_url,
            candidate_id=c.candidate_id,
            canonical_url=c.canonical_url,
            video_id=c.platform_video_id,
            creator=c.creator_name or "unknown",
            title=c.title or "",
            views=c.views or 0,
            likes=c.likes or 0,
            comments=c.comments or 0,
            shares=c.shares or 0,
            publish_time=c.discovered_at.isoformat(),
            status="metadata_only",
            category="Technology"
        )
        save_video_record(db_rec)

    # ── STAGE 1b: LLM SELECTION ───────────────────────────────────────────────
    # Format candidates for selection (excluding URLs)
    candidates_data = []
    for c in scored_candidates:
        candidates_data.append({
            "candidate_id": c.candidate_id,
            "platform": c.platform,
            "title": c.title or "",
            "creator": c.creator_name or "",
            "views": c.views or 0,
            "likes": c.likes or 0,
            "comments": c.comments or 0,
            "shares": c.shares or 0,
            "publish_time": c.discovered_at.isoformat()
        })

    selections = select_videos_via_hermes(
        candidates=candidates_data,
        target_count=target_downloads,
        retry_limit=HERMES_RETRY_LIMIT
    )

    # Lookup mapping for resolution
    id_to_candidate = {c.candidate_id: c for c in scored_candidates}
    selected_candidates: List[VideoCandidate] = []

    for sel in selections:
        cand_id = sel["candidate_id"]
        candidate = id_to_candidate.get(cand_id)
        if candidate is None:
            # Rejects unknown IDs returned by LLM
            rejected_items.append({
                "candidate_id": cand_id,
                "platform": "unknown",
                "stage": "SELECTION",
                "reason_code": "LLM_UNKNOWN_CANDIDATE_ID"
            })
            continue
        
        log_state_transition(cand_id, "RANKED", "SELECTED")
        selected_candidates.append(candidate)

    # Build fallback queues
    selected_ids = {c.candidate_id for c in selected_candidates}
    backup_pool = [c for c in scored_candidates if c.candidate_id not in selected_ids]

    all_potential_candidates = selected_candidates + backup_pool

    # ── STAGE 2: PROCESSING & DOWNLOADING VIA SHARED MANAGER ────────────────
    # Build DownloadItems for every candidate that passes URL reality checks,
    # then hand them to the single shared DownloadManager.
    probe = MetadataProbe()
    items: List[DownloadItem] = []
    selection_by_id = {s["candidate_id"]: s for s in selections}

    for candidate in all_potential_candidates:
        cand_id = candidate.candidate_id

        # 1. Syntactic URL validation
        val_res = resolve_and_validate_url(candidate.source_url)
        if not val_res.valid:
            log_state_transition(cand_id, "SELECTED", "REJECTED")
            rejected_items.append({
                "candidate_id": cand_id,
                "platform": candidate.platform,
                "source_url": candidate.source_url,
                "stage": "URL_VALIDATION",
                "reason_code": val_res.reason_code or "URL_VALIDATION_FAILED"
            })
            continue

        log_state_transition(cand_id, "SELECTED", "URL_VALIDATED")

        # 2. Live Metadata Probing & Verification
        meta_res = probe.extract(candidate.source_url)
        if meta_res is None:
            log_state_transition(cand_id, "URL_VALIDATED", "REJECTED")
            rejected_items.append({
                "candidate_id": cand_id,
                "platform": candidate.platform,
                "source_url": candidate.source_url,
                "stage": "METADATA_PROBE",
                "reason_code": "VIDEO_METADATA_NOT_FOUND"
            })
            continue

        if not meta_res.platform_video_id:
            log_state_transition(cand_id, "URL_VALIDATED", "REJECTED")
            rejected_items.append({
                "candidate_id": cand_id,
                "platform": candidate.platform,
                "source_url": candidate.source_url,
                "stage": "METADATA_PROBE",
                "reason_code": "PLATFORM_VIDEO_ID_MISSING"
            })
            continue

        # Check syntax ID against probed ID
        if val_res.platform_video_id and meta_res.platform_video_id != val_res.platform_video_id:
            log_state_transition(cand_id, "URL_VALIDATED", "REJECTED")
            rejected_items.append({
                "candidate_id": cand_id,
                "platform": candidate.platform,
                "source_url": candidate.source_url,
                "stage": "METADATA_PROBE",
                "reason_code": "PLATFORM_VIDEO_ID_MISMATCH"
            })
            continue

        log_state_transition(cand_id, "URL_VALIDATED", "METADATA_VERIFIED")

        sel_info = selection_by_id.get(cand_id, {})
        items.append(DownloadItem(
            mode=AI_MODE,
            original_url=candidate.source_url,
            platform=meta_res.platform,
            platform_video_id=meta_res.platform_video_id,
            canonical_url=meta_res.canonical_url,
            extra={
                "candidate_id": cand_id,
                "title": candidate.title or "",
                "creator": candidate.creator_name or "",
                "subcategory": sel_info.get("subcategory") or "technology",
                "trend_score": sel_info.get("trend_score", 0),
                "selection_reason": ", ".join(sel_info.get("reason_codes", [])),
                "views": candidate.views,
                "likes": candidate.likes,
                "comments": candidate.comments,
                "shares": candidate.shares,
            },
        ))

    if items:
        manager = DownloadManager()
        result = manager.download(items, limit=target_downloads)
    else:
        result = {
            "status": "FAILED",
            "mode": AI_MODE,
            "input_count": 0,
            "valid_count": 0,
            "duplicate_count": 0,
            "download_attempted_count": 0,
            "downloaded_count": 0,
            "failed_count": 0,
            "downloaded_items": [],
            "failed_items": [],
            "skipped_items": [],
        }

    # Persist richer database records for every verified download
    for dl in result["downloaded_items"]:
        db_rec = VideoRecord(
            platform=dl.get("platform") or "",
            url=dl.get("source_url") or "",
            candidate_id=dl.get("candidate_id"),
            canonical_url=dl.get("canonical_url"),
            video_id=dl.get("platform_video_id"),
            creator=dl.get("creator") or "unknown",
            title=dl.get("title") or "",
            status="fully_processed",
            local_path=dl.get("local_path"),
            category="Technology",
            publish_time=timestamp
        )
        save_video_record(db_rec)

    # ── SUMMARY & REPORT ──────────────────────────────────────────────────────
    # Truthful status: SUCCESS only when the full target was reached.
    if result["downloaded_count"] >= target_downloads:
        execution_status = "SUCCESS"
    elif result["downloaded_count"] > 0:
        execution_status = "PARTIAL_SUCCESS"
    else:
        execution_status = "FAILED"

    summary = {
        "mode": APP_MODE,
        "execution_status": execution_status,
        "input_count": raw_count,
        "valid_count": len(scored_candidates),
        "valid_unique_count": len(scored_candidates),
        "duplicate_count": raw_count - len(unique_candidates),
        "download_attempted_count": result["download_attempted_count"],
        "media_verified_count": result["downloaded_count"],
        "download_failed_count": result["failed_count"],
        "downloaded_count": result["downloaded_count"],
        "downloaded_items": result["downloaded_items"],
        "failed_items": result["failed_items"],
        "skipped_items": result["skipped_items"],
        "rejected_items": rejected_items,
        "errors_logged": errors_logged,
        "evidence": {
            "discovery_source": "platforms_api",
            "retrieved_at": timestamp,
            "excel_file": None,
            "worksheet": None
        }
    }

    # Write report
    today_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = OUTPUT_DIR / f"summary_tech_{today_str}.json"
    try:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        logger.info(f"[TECH] Verified report saved to {report_path}")
    except Exception as exc:
        logger.error(f"[TECH] Failed to save execution report: {exc}")

    return summary
