import os
import pytest
import openpyxl
import importlib
from unittest.mock import patch, MagicMock
from agent.tech_models import VideoCandidate, VerifiedDownloadCandidate
from components.url_validator import resolve_and_validate_url
from tools.downloader import download_video, VideoDownloader
from agent.tech_workflow import run_tech_workflow
from agent.excel_import import run_excel_import
from tools.hermes_selector import RankingResponse, validate_selected_candidate_ids, SelectionValidationError

# Helper to create a dummy Excel file
def create_dummy_excel(path, rows_data):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TestSheet"
    for r_idx, cols in enumerate(rows_data, 1):
        for c_idx, val in enumerate(cols, 1):
            ws.cell(row=r_idx, column=c_idx, value=val)
    wb.save(path)
    wb.close()


# Requirement 1: Real TikTok URL download and verification
@pytest.mark.skipif(os.getenv("RUN_REAL_NET_TESTS") != "true", reason="Requires real network access")
def test_real_tiktok_url_downloads_successfully():
    url = "https://www.tiktok.com/@bachhocce/video/7661977266578083090"
    val_res = resolve_and_validate_url(url)
    assert val_res.valid is True
    
    verified = VerifiedDownloadCandidate(
        candidate_id="real_test",
        platform=val_res.platform,
        source_url=url,
        canonical_url=val_res.normalized_url or url,
        platform_video_id=val_res.platform_video_id
    )
    
    from config.settings import DOWNLOAD_DIR
    res = download_video(verified, str(DOWNLOAD_DIR))
    assert res["status"] == "success"
    assert os.path.exists(res["local_path"])
    
    from components.media_verifier import verify_downloaded_media
    verify_res = verify_downloaded_media(res["local_path"])
    assert verify_res is not None


# Requirement 2: Placeholders are rejected in LIVE mode
def test_placeholders_rejected_in_live_mode():
    with patch("config.settings.APP_MODE", "LIVE"):
        res = resolve_and_validate_url("https://www.tiktok.com/@creator1/video/1234567890123456781")
        assert res.valid is False
        assert res.reason_code == "PLACEHOLDER_PATTERN"


# Requirement 3: < 5 real unique candidates returns INSUFFICIENT_REAL_CANDIDATES
@patch("agent.tech_workflow.search_tiktok")
@patch("agent.tech_workflow.search_douyin")
@patch("agent.tech_workflow.search_facebook_reels")
def test_insufficient_real_candidates(mock_fb, mock_douyin, mock_tiktok):
    from database.models import VideoRecord
    mock_tiktok.return_value = [
        VideoRecord(platform="tiktok", url="https://www.tiktok.com/@creator/video/1111111111111111111", creator="c1", title="title1", publish_time="2026-08-02T00:00:00Z"),
        VideoRecord(platform="tiktok", url="https://www.tiktok.com/@creator/video/2222222222222222222", creator="c2", title="title2", publish_time="2026-08-02T00:00:00Z"),
    ]
    mock_douyin.return_value = []
    mock_fb.return_value = []

    with patch("agent.tech_workflow.APP_MODE", "LIVE"):
        summary = run_tech_workflow(target_downloads=5)
        assert summary["execution_status"] == "INSUFFICIENT_REAL_CANDIDATES"
        assert summary["valid_unique_count"] == 2


# Requirement 4: LLM cannot select unknown ID
def test_llm_cannot_select_unknown_id():
    response = RankingResponse.model_validate({
        "selected": [
            {
                "candidate_id": "cand_unknown",
                "trend_score": 90,
                "confidence": 0.9,
                "reason_codes": ["HIGH_VIEW_VELOCITY"]
            }
        ]
    })
    with pytest.raises(SelectionValidationError, match="LLM_UNKNOWN_CANDIDATE_ID"):
        validate_selected_candidate_ids(response, {"cand_valid"})


# Requirement 5: Duplicate URLs do not create duplicate downloads
@patch("agent.tech_workflow.search_tiktok")
@patch("agent.tech_workflow.search_douyin")
@patch("agent.tech_workflow.search_facebook_reels")
def test_duplicate_urls_deduplicated(mock_fb, mock_douyin, mock_tiktok):
    from database.models import VideoRecord
    mock_tiktok.return_value = [
        VideoRecord(platform="tiktok", url="https://www.tiktok.com/@creator/video/1111111111111111111", creator="c1", title="title1", publish_time="2026-08-02T00:00:00Z"),
        VideoRecord(platform="tiktok", url="https://www.tiktok.com/@creator/video/1111111111111111111", creator="c1", title="title1", publish_time="2026-08-02T00:00:00Z"),
    ]
    mock_douyin.return_value = []
    mock_fb.return_value = []

    with patch("agent.tech_workflow.APP_MODE", "LIVE"):
        summary = run_tech_workflow(target_downloads=5)
        assert summary["execution_status"] == "INSUFFICIENT_REAL_CANDIDATES"
        assert summary["valid_unique_count"] == 1


# Requirement 6 & 7: Excel imports only column A, ignores B onward
def test_excel_import_ignores_b_onward(tmp_path):
    excel_path = tmp_path / "test_import.xlsx"
    rows = [
        ["url", "ignored_header_b"],
        ["https://www.tiktok.com/@alpha/video/1111111111111111111", "ignored_val_b1"],
        ["https://www.tiktok.com/@beta/video/2222222222222222222", "ignored_val_b2"],
    ]
    create_dummy_excel(excel_path, rows)
    
    with patch("agent.excel_import.MetadataProbe") as mock_probe_class, \
         patch("agent.excel_import.download_video") as mock_dl, \
         patch("agent.excel_import.is_already_downloaded", return_value=False), \
         patch("agent.excel_import.verify_downloaded_media") as mock_verify:
         
        from components.metadata_probe import VerifiedVideoMetadata
        mock_probe_class.return_value.extract.side_effect = lambda url: VerifiedVideoMetadata(
            platform="tiktok",
            platform_video_id=url.split("/")[-1],
            canonical_url=url,
            title="title",
            creator_name="creator",
            duration_seconds=10.0
        )
        mock_dl.return_value = {"status": "success", "local_path": "dummy.mp4"}
        mock_verify.return_value = {"duration": 10.0}

        summary = run_excel_import(str(excel_path))
        
        assert summary["input_count"] == 2
        assert summary["valid_unique_count"] == 2
        assert len(summary["downloaded_items"]) == 2


# Requirement 8: Invalid URLs, blanks, headers, and duplicates report correct row numbers
def test_excel_reports_correct_row_numbers(tmp_path):
    excel_path = tmp_path / "test_rows.xlsx"
    rows = [
        ["link"], # row 1 (header)
        ["https://www.tiktok.com/@alpha/video/1111111111111111111"], # row 2 (valid)
        ["invalid-url"], # row 3 (invalid)
        [None], # row 4 (blank)
        ["https://www.tiktok.com/@alpha/video/1111111111111111111"], # row 5 (duplicate)
    ]
    create_dummy_excel(excel_path, rows)
    
    with patch("agent.excel_import.MetadataProbe") as mock_probe_class, \
         patch("agent.excel_import.download_video") as mock_dl, \
         patch("agent.excel_import.is_already_downloaded", return_value=False), \
         patch("agent.excel_import.verify_downloaded_media") as mock_verify:
         
        from components.metadata_probe import VerifiedVideoMetadata
        mock_probe_class.return_value.extract.side_effect = lambda url: VerifiedVideoMetadata(
            platform="tiktok",
            platform_video_id="1111111111111111111",
            canonical_url=url,
            title="title",
            creator_name="creator",
            duration_seconds=10.0
        )
        mock_dl.return_value = {"status": "success", "local_path": "dummy.mp4"}
        mock_verify.return_value = {}

        summary = run_excel_import(str(excel_path))
        
        rejected = summary["rejected_items"]
        row3_rej = next(r for r in rejected if r["row_number"] == 3)
        assert row3_rej["reason_code"] == "INVALID_SCHEME"
        row5_rej = next(r for r in rejected if r["row_number"] == 5)
        assert row5_rej["reason_code"] == "DUPLICATE_URL"


# Requirement 9: Failed Excel URL does not stop subsequent URLs
def test_excel_failed_url_does_not_abort(tmp_path):
    excel_path = tmp_path / "test_fail.xlsx"
    rows = [
        ["https://www.tiktok.com/@alpha/video/1111111111111111111"], # row 1 (fails)
        ["https://www.tiktok.com/@beta/video/2222222222222222222"], # row 2 (succeeds)
    ]
    create_dummy_excel(excel_path, rows)
    
    with patch("agent.excel_import.MetadataProbe") as mock_probe_class, \
         patch("agent.excel_import.download_video") as mock_dl, \
         patch("agent.excel_import.is_already_downloaded", return_value=False), \
         patch("agent.excel_import.verify_downloaded_media") as mock_verify:
         
        from components.metadata_probe import VerifiedVideoMetadata
        mock_probe_class.return_value.extract.side_effect = lambda url: VerifiedVideoMetadata(
            platform="tiktok",
            platform_video_id=url.split("/")[-1],
            canonical_url=url,
            title="title",
            creator_name="creator",
            duration_seconds=10.0
        )
        
        def dl_side_effect(candidate, target_dir):
            if "1111111111111111111" in candidate.source_url:
                return {"status": "failed", "error_message": "Network error"}
            return {"status": "success", "local_path": "dummy.mp4"}
            
        mock_dl.side_effect = dl_side_effect
        mock_verify.return_value = {}

        summary = run_excel_import(str(excel_path))
        
        assert summary["download_attempted_count"] == 2
        assert summary["media_verified_count"] == 1
        assert summary["download_failed_count"] == 1
        assert len(summary["downloaded_items"]) == 1
        assert summary["downloaded_items"][0]["platform_video_id"] == "2222222222222222222"


# Requirement 10: TEST mode uses fixtures, test directory, and is labelled TEST
def test_test_mode_configuration():
    with patch.dict(os.environ, {"APP_MODE": "TEST"}):
        import config.settings
        importlib.reload(config.settings)
        assert "downloads_test" in str(config.settings.DOWNLOAD_DIR)
        assert "trend_hunter_test.db" in str(config.settings.DB_PATH)
        assert config.settings.USE_MOCK_FALLBACK is True

    # Reset
    with patch.dict(os.environ, {"APP_MODE": "LIVE"}):
        import config.settings
        importlib.reload(config.settings)
