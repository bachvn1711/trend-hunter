"""
agent/excel_import.py
---------------------
Workflow B: Imports video URLs from Excel (column A) and downloads them sequentially.
"""

import os
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List

import openpyxl

from config.settings import DOWNLOAD_DIR, OUTPUT_DIR, APP_MODE
from components.url_validator import resolve_and_validate_url
from components.metadata_probe import MetadataProbe
from components.media_verifier import verify_downloaded_media
from tools.downloader import download_video
from tools.download_history import is_already_downloaded, mark_downloaded
from database.db_manager import init_db, save_video_record
from database.models import VideoRecord
from agent.tech_models import VerifiedDownloadCandidate

logger = logging.getLogger("trend_hunter.excel_import")


def run_excel_import(file_path: str) -> Dict[str, Any]:
    logger.info(f"Starting Excel Import from file: {file_path}")
    init_db()

    timestamp = datetime.now(timezone.utc).isoformat()
    path_obj = Path(file_path)
    excel_filename = path_obj.name

    errors_logged: List[Dict[str, str]] = []
    rejected_items: List[Dict[str, Any]] = []
    downloaded_items: List[Dict[str, Any]] = []

    # 1. Load Excel Worksheet
    try:
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        ws_name = wb.sheetnames[0]
        ws = wb[ws_name]
    except Exception as exc:
        err_msg = f"Failed to load Excel file: {exc}"
        logger.error(err_msg)
        return {
            "mode": APP_MODE,
            "execution_status": "FAILED",
            "input_count": 0,
            "valid_unique_count": 0,
            "download_attempted_count": 0,
            "media_verified_count": 0,
            "download_failed_count": 0,
            "downloaded_count": 0,
            "downloaded_items": [],
            "rejected_items": [],
            "errors_logged": [{"platform": "excel", "error_message": err_msg}],
            "evidence": {
                "discovery_source": None,
                "retrieved_at": None,
                "excel_file": excel_filename,
                "worksheet": None
            }
        }

    # Header indicators to ignore
    ignored_headers = {"url", "video_url", "link", "video url", "video_links", "video links"}

    raw_cells = []
    # Read Column A starting from row 1
    # We iterate through the cells until we find no more or arbitrary limit (e.g. 1000)
    for row_idx in range(1, 1001):
        cell_val = ws.cell(row=row_idx, column=1).value
        if cell_val is None:
            # We don't stop immediately just in case there are intermediate blanks,
            # but we keep reading up to max_row of sheet.
            # However, with read_only=True, max_row is not always reliable.
            # Let's check if the workbook has reached max_row.
            if row_idx > (ws.max_row or 100):
                break
            continue
        
        val_str = str(cell_val).strip()
        if not val_str:
            continue
        
        # Check if header
        if val_str.lower() in ignored_headers:
            logger.info(f"Ignoring header-like cell at row {row_idx}: '{val_str}'")
            continue
            
        raw_cells.append((row_idx, val_str))

    wb.close()

    input_count = len(raw_cells)

    # 2. Validate, Normalize, and Deduplicate URLs
    seen_canonical_urls = set()
    seen_video_ids = set()
    
    unique_candidates = []
    duplicate_rows = []
    invalid_rows = []
    already_downloaded_rows = []

    for row_idx, url in raw_cells:
        # Validate URL syntactically
        val_res = resolve_and_validate_url(url)
        if not val_res.valid:
            invalid_rows.append((row_idx, url, val_res.reason_code))
            rejected_items.append({
                "candidate_id": f"row_{row_idx}",
                "platform": val_res.platform or "unknown",
                "source_url": url,
                "stage": "URL_VALIDATION",
                "reason_code": val_res.reason_code or "INVALID_URL",
                "row_number": row_idx
            })
            continue

        canonical_url = val_res.normalized_url or url
        video_id = val_res.platform_video_id

        # Check for duplicates in current file
        if canonical_url in seen_canonical_urls or (video_id and video_id in seen_video_ids):
            duplicate_rows.append((row_idx, url))
            rejected_items.append({
                "candidate_id": f"row_{row_idx}",
                "platform": val_res.platform,
                "source_url": url,
                "stage": "DEDUPLICATION",
                "reason_code": "DUPLICATE_URL",
                "row_number": row_idx
            })
            continue

        # Check for already downloaded
        if is_already_downloaded(canonical_url, video_id):
            already_downloaded_rows.append((row_idx, url))
            continue

        seen_canonical_urls.add(canonical_url)
        if video_id:
            seen_video_ids.add(video_id)

        unique_candidates.append({
            "row_number": row_idx,
            "original_url": url,
            "canonical_url": canonical_url,
            "platform_video_id": video_id,
            "platform": val_res.platform
        })

    valid_unique_count = len(unique_candidates)

    # Display Import Summary
    print("\n" + "=" * 50)
    print("               EXCEL IMPORT SUMMARY               ")
    print("=" * 50)
    print(f"File Name:                 {excel_filename}")
    print(f"Worksheet Name:            {ws_name}")
    print(f"Total Non-Empty Cells:     {input_count}")
    print(f"Valid Unique URLs:         {valid_unique_count}")
    print(f"Invalid Rows:              {len(invalid_rows)}")
    print(f"Duplicate URLs:            {len(duplicate_rows)}")
    print(f"Already Downloaded URLs:   {len(already_downloaded_rows)}")
    print("=" * 50)

    if invalid_rows:
        print("\nInvalid Rows Details:")
        for r_num, r_url, r_code in invalid_rows:
            print(f"  Row {r_num}: {r_url} -> Reason: {r_code}")
            
    if duplicate_rows:
        print("\nDuplicate URLs Details:")
        for r_num, r_url in duplicate_rows:
            print(f"  Row {r_num}: {r_url}")
            
    print("\nProceeding to downloads...\n")

    # 3. Sequential Downloading and Verification
    download_attempted_count = 0
    media_verified_count = 0
    download_failed_count = 0

    probe = MetadataProbe()

    for cand in unique_candidates:
        row_number = cand["row_number"]
        original_url = cand["original_url"]
        platform = cand["platform"]

        # Extraction / Probing
        meta_res = probe.extract(original_url)
        if meta_res is None:
            download_failed_count += 1
            errors_logged.append({
                "platform": platform,
                "error_message": f"Row {row_number}: Live metadata extraction failed for {original_url}"
            })
            rejected_items.append({
                "candidate_id": f"row_{row_number}",
                "platform": platform,
                "source_url": original_url,
                "stage": "METADATA_PROBE",
                "reason_code": "VIDEO_METADATA_NOT_FOUND",
                "row_number": row_number
            })
            continue

        if not meta_res.platform_video_id:
            download_failed_count += 1
            errors_logged.append({
                "platform": platform,
                "error_message": f"Row {row_number}: Missing platform video ID for {original_url}"
            })
            rejected_items.append({
                "candidate_id": f"row_{row_number}",
                "platform": platform,
                "source_url": original_url,
                "stage": "METADATA_PROBE",
                "reason_code": "PLATFORM_VIDEO_ID_MISSING",
                "row_number": row_number
            })
            continue

        # Construct VerifiedDownloadCandidate
        verified_candidate = VerifiedDownloadCandidate(
            candidate_id=f"row_{row_number}",
            platform=meta_res.platform,
            source_url=original_url,
            canonical_url=meta_res.canonical_url,
            platform_video_id=meta_res.platform_video_id
        )

        download_attempted_count += 1

        # Download Video
        try:
            dl_res = download_video(verified_candidate, str(DOWNLOAD_DIR))
        except Exception as exc:
            logger.error(f"Download crashed for Row {row_number} URL {original_url}: {exc}")
            dl_res = {"status": "failed", "error_message": str(exc)}

        if dl_res.get("status") != "success":
            download_failed_count += 1
            err_msg = dl_res.get("error_message", "unknown error")
            errors_logged.append({
                "platform": verified_candidate.platform,
                "error_message": f"Row {row_number} download failed: {err_msg}"
            })
            continue

        local_path = dl_res["local_path"]

        # Media Verification
        try:
            verify_res = verify_downloaded_media(local_path)
        except Exception as dve:
            download_failed_count += 1
            logger.error(f"Media verification failed for Row {row_number} path {local_path}: {dve}")
            errors_logged.append({
                "platform": verified_candidate.platform,
                "error_message": f"Row {row_number} media verification failed: {dve}"
            })
            rejected_items.append({
                "candidate_id": f"row_{row_number}",
                "platform": verified_candidate.platform,
                "source_url": original_url,
                "stage": "MEDIA_VERIFICATION",
                "reason_code": str(dve),
                "row_number": row_number
            })
            # Cleanup file
            try:
                if os.path.exists(local_path):
                    os.remove(local_path)
            except Exception:
                pass
            continue

        # Successful Download & Verification
        media_verified_count += 1

        db_rec = VideoRecord(
            platform=verified_candidate.platform,
            url=original_url,
            candidate_id=verified_candidate.candidate_id,
            canonical_url=verified_candidate.canonical_url,
            video_id=verified_candidate.platform_video_id,
            creator=meta_res.creator_name or "unknown",
            title=meta_res.title or "",
            status="fully_processed",
            local_path=local_path,
            category="Excel Import",
            publish_time=timestamp
        )
        save_video_record(db_rec)

        # Write sidecar JSON file
        json_path = DOWNLOAD_DIR / f"{verified_candidate.platform_video_id}.json"
        sidecar_data = {
            "import_source": "excel",
            "excel_file": excel_filename,
            "worksheet": ws_name,
            "row_number": row_number,
            "original_url": original_url,
            "canonical_url": verified_candidate.canonical_url,
            "platform_video_id": verified_candidate.platform_video_id,
            "download_timestamp": timestamp,
            "status": "success",
            "verification_result": verify_res,
            "local_path": str(Path(local_path).resolve())
        }
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(sidecar_data, f, indent=2, ensure_ascii=False)

        # Mark in download history
        mark_downloaded(verified_candidate.canonical_url, verified_candidate.platform_video_id, local_path, record=db_rec)

        downloaded_items.append({
            "candidate_id": verified_candidate.candidate_id,
            "platform": verified_candidate.platform,
            "source_url": original_url,
            "canonical_url": verified_candidate.canonical_url,
            "platform_video_id": verified_candidate.platform_video_id,
            "local_path": local_path,
            "media_verified": True
        })

    # Summary Execution Status
    # Never report SUCCESS unless all unique valid URLs were successfully downloaded & verified
    if media_verified_count == valid_unique_count and valid_unique_count > 0:
        execution_status = "SUCCESS"
    elif media_verified_count > 0:
        execution_status = "PARTIAL_SUCCESS"
    else:
        execution_status = "FAILED"

    summary = {
        "mode": APP_MODE,
        "execution_status": execution_status,
        "input_count": input_count,
        "valid_unique_count": valid_unique_count,
        "download_attempted_count": download_attempted_count,
        "media_verified_count": media_verified_count,
        "download_failed_count": download_failed_count,
        "downloaded_count": media_verified_count,
        "downloaded_items": downloaded_items,
        "rejected_items": rejected_items,
        "errors_logged": errors_logged,
        "evidence": {
            "discovery_source": None,
            "retrieved_at": None,
            "excel_file": excel_filename,
            "worksheet": ws_name
        }
    }

    # Save summary report
    today_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = OUTPUT_DIR / f"summary_excel_{today_str}.json"
    try:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        logger.info(f"Excel execution summary saved to {report_path}")
    except Exception as exc:
        logger.error(f"Failed to save Excel execution report: {exc}")

    return summary
