"""
agent/excel_import.py
---------------------
Option 2: import video URLs from an Excel file.

Reads ONLY the first worksheet and ONLY column A, starting at A1. Every
non-empty cell in column A (after trimming and ignoring header values such
as 'url', 'link', ...) is treated as one video URL. Everything else is
ignored. URLs are validated, normalized and deduplicated before download,
then downloaded through the shared DownloadManager.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl

from config.settings import OUTPUT_DIR, APP_MODE
from components.url_validator import resolve_and_validate_url
from tools.download_manager import DownloadManager, DownloadItem, EXCEL_MODE
from tools.download_history import is_already_downloaded
from database.db_manager import init_db, save_video_record
from database.models import VideoRecord

logger = logging.getLogger("trend_hunter.excel_import")

# Header values in column A that are ignored.
IGNORED_HEADERS = {"url", "video_url", "link", "video link", "video_links", "video links"}


# ── Parsing ───────────────────────────────────────────────────────────────────

def parse_excel(file_path: str) -> Tuple[str, str, List[Tuple[int, str]]]:
    """
    Reads only column A of the first worksheet.

    Returns (excel_filename, worksheet_name, raw_cells) where raw_cells is a
    list of (row_number, trimmed_value) preserving the Excel row number.
    """
    path_obj = Path(file_path)
    excel_filename = path_obj.name

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    ws_name = wb.sheetnames[0]
    ws = wb[ws_name]

    raw_cells: List[Tuple[int, str]] = []
    max_row = ws.max_row or 0
    for row_idx in range(1, max_row + 1):
        cell_val = ws.cell(row=row_idx, column=1).value
        if cell_val is None:
            continue
        val_str = str(cell_val).strip()
        if not val_str:
            continue
        if val_str.lower() in IGNORED_HEADERS:
            logger.info(f"Ignoring header-like cell at row {row_idx}: '{val_str}'")
            continue
        raw_cells.append((row_idx, val_str))
    wb.close()
    return excel_filename, ws_name, raw_cells


# ── Validation / preview ──────────────────────────────────────────────────────

def build_excel_download_items(file_path: str) -> Dict[str, Any]:
    """
    Parses an Excel file, validates / normalizes / deduplicates every URL in
    column A and returns a preview structure with the download candidates.
    """
    excel_filename, ws_name, raw_cells = parse_excel(file_path)

    seen_canonical_urls: set = set()
    seen_video_ids: set = set()

    valid_items: List[DownloadItem] = []
    invalid_rows: List[Dict[str, Any]] = []
    duplicate_rows: List[Dict[str, Any]] = []
    already_downloaded_rows: List[Dict[str, Any]] = []

    for row_idx, url in raw_cells:
        val_res = resolve_and_validate_url(url)
        if not val_res.valid:
            invalid_rows.append({
                "row_number": row_idx,
                "original_url": url,
                "reason_code": val_res.reason_code or "INVALID_URL",
            })
            continue

        canonical_url = val_res.normalized_url or url
        video_id = val_res.platform_video_id

        if canonical_url in seen_canonical_urls or (video_id and video_id in seen_video_ids):
            duplicate_rows.append({"row_number": row_idx, "original_url": url})
            continue

        if is_already_downloaded(canonical_url, video_id):
            already_downloaded_rows.append({"row_number": row_idx, "original_url": url})
            continue

        seen_canonical_urls.add(canonical_url)
        if video_id:
            seen_video_ids.add(video_id)

        valid_items.append(DownloadItem(
            mode=EXCEL_MODE,
            original_url=url,
            platform=val_res.platform or "",
            platform_video_id=video_id or "",
            canonical_url=canonical_url,
            extra={
                "excel_file": excel_filename,
                "worksheet": ws_name,
                "row_number": row_idx,
            },
        ))

    return {
        "excel_filename": excel_filename,
        "worksheet": ws_name,
        "raw_cells": raw_cells,
        "input_count": len(raw_cells),
        "items": valid_items,
        "valid_count": len(valid_items),
        "invalid_rows": invalid_rows,
        "duplicate_rows": duplicate_rows,
        "already_downloaded_rows": already_downloaded_rows,
    }


def print_excel_preview(preview: Dict[str, Any]) -> None:
    """Prints the preview summary requested before any download starts."""
    print("\n" + "=" * 50)
    print("               EXCEL DOWNLOAD PREVIEW")
    print("=" * 50)
    print(f"Excel File:               {preview['excel_filename']}")
    print(f"Worksheet:                {preview['worksheet']}")
    print(f"Non-empty cells (col A):  {preview['input_count']}")
    print(f"Valid unique URLs:        {preview['valid_count']}")
    print(f"Invalid rows:             {len(preview['invalid_rows'])}")
    print(f"Duplicate URLs:           {len(preview['duplicate_rows'])}")
    print(f"Already-downloaded URLs:  {len(preview['already_downloaded_rows'])}")
    print("=" * 50)

    if preview["invalid_rows"]:
        print("\nInvalid rows:")
        for row in preview["invalid_rows"]:
            print(f"  Row {row['row_number']}: {row['original_url']} -> {row['reason_code']}")
    if preview["duplicate_rows"]:
        print("\nDuplicate URLs:")
        for row in preview["duplicate_rows"]:
            print(f"  Row {row['row_number']}: {row['original_url']}")
    if preview["already_downloaded_rows"]:
        print("\nAlready-downloaded URLs:")
        for row in preview["already_downloaded_rows"]:
            print(f"  Row {row['row_number']}: {row['original_url']}")
    if preview["items"]:
        print("\nTo be downloaded:")
        for item in preview["items"]:
            print(f"  Row {item.extra['row_number']}: {item.original_url}")


# ── Main workflow ─────────────────────────────────────────────────────────────

def run_excel_import(file_path: str) -> Dict[str, Any]:
    """
    Parses the Excel file and downloads every valid, unique URL through the
    shared DownloadManager. Continues after individual failures.
    """
    logger.info(f"Starting Excel Import from file: {file_path}")
    init_db()

    timestamp = datetime.now(timezone.utc).isoformat()

    try:
        preview = build_excel_download_items(file_path)
    except Exception as exc:
        err_msg = f"Failed to load Excel file: {exc}"
        logger.error(err_msg)
        path_obj = Path(file_path)
        return {
            "mode": EXCEL_MODE,
            "execution_status": "FAILED",
            "status": "FAILED",
            "input_count": 0,
            "valid_count": 0,
            "duplicate_count": 0,
            "download_attempted_count": 0,
            "downloaded_count": 0,
            "failed_count": 0,
            "downloaded_items": [],
            "failed_items": [],
            "skipped_items": [],
            "valid_unique_count": 0,
            "media_verified_count": 0,
            "download_failed_count": 0,
            "rejected_items": [{"row_number": None, "reason_code": "EXCEL_LOAD_FAILED"}],
            "errors_logged": [{"platform": "excel", "error_message": err_msg}],
            "evidence": {
                "discovery_source": "excel",
                "retrieved_at": timestamp,
                "excel_file": path_obj.name,
                "worksheet": None,
            },
        }

    print_excel_preview(preview)

    manager = DownloadManager()
    result = manager.download(preview["items"])

    # Merge input-level Excel statistics
    result["input_count"] = preview["input_count"]
    result["valid_count"] = preview["valid_count"]
    result["duplicate_count"] = len(preview["duplicate_rows"])
    result["excel_file"] = preview["excel_filename"]
    result["worksheet"] = preview["worksheet"]

    skipped: List[Dict[str, Any]] = []
    for row in preview["invalid_rows"]:
        skipped.append({
            "mode": EXCEL_MODE,
            "row_number": row["row_number"],
            "original_url": row["original_url"],
            "source_url": row["original_url"],
            "canonical_url": row["original_url"],
            "platform": "",
            "platform_video_id": "",
            "status": "skipped",
            "reason_code": row["reason_code"],
        })
    for row in preview["duplicate_rows"]:
        skipped.append({
            "mode": EXCEL_MODE,
            "row_number": row["row_number"],
            "original_url": row["original_url"],
            "source_url": row["original_url"],
            "canonical_url": row["original_url"],
            "platform": "",
            "platform_video_id": "",
            "status": "skipped",
            "reason_code": "DUPLICATE",
        })
    for row in preview["already_downloaded_rows"]:
        skipped.append({
            "mode": EXCEL_MODE,
            "row_number": row["row_number"],
            "original_url": row["original_url"],
            "source_url": row["original_url"],
            "canonical_url": row["original_url"],
            "platform": "",
            "platform_video_id": "",
            "status": "skipped",
            "reason_code": "ALREADY_DOWNLOADED",
        })
    skipped.extend(result["skipped_items"])
    result["skipped_items"] = skipped

    # Persist richer database records for verified downloads
    for dl in result["downloaded_items"]:
        db_rec = VideoRecord(
            platform=dl.get("platform") or "",
            url=dl.get("source_url") or "",
            canonical_url=dl.get("canonical_url"),
            video_id=dl.get("platform_video_id"),
            creator=dl.get("creator") or "unknown",
            title=dl.get("title") or "",
            status="fully_processed",
            local_path=dl.get("local_path"),
            category="Excel Import",
            publish_time=timestamp,
        )
        save_video_record(db_rec)

    # Legacy aliases used by older report renderers / tests
    result["execution_status"] = result["status"]
    result["valid_unique_count"] = result["valid_count"]
    result["media_verified_count"] = result["downloaded_count"]
    result["download_failed_count"] = result["failed_count"]
    result["rejected_items"] = result["skipped_items"]

    result["errors_logged"] = [
        {
            "platform": f["platform"] or "unknown",
            "error_message": f.get("error_message") or f.get("reason_code", "failed"),
        }
        for f in result["failed_items"]
    ]
    result["evidence"] = {
        "discovery_source": "excel",
        "retrieved_at": timestamp,
        "excel_file": preview["excel_filename"],
        "worksheet": preview["worksheet"],
    }

    _save_report(result)
    return result


def _save_report(result: Dict[str, Any]) -> None:
    today_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = OUTPUT_DIR / f"summary_excel_{today_str}.json"
    try:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        logger.info(f"Excel execution summary saved to {report_path}")
    except Exception as exc:
        logger.error(f"Failed to save Excel execution report: {exc}")
