import json
import pytest
from unittest.mock import patch, MagicMock

from database.models import VideoRecord
from tools.local_llm import (
    clean_and_parse_deepseek_json,
    validate_tech_analysis_schema,
    get_tech_analysis_fallback,
    analyze_tech_trend
)
from agent.workflow import deduplicate_candidates

# 1. Classification & Schema Validation Tests

def test_clean_and_parse_deepseek_json():
    raw_response = """
    <thought>
    The video is very engaging and shows a smart desk gadget.
    We should classify it under Smart Technology.
    </thought>
    ```json
    {
      "summary": "AI smart desk gadget showcase.",
      "detected_subcategory": "Smart Technology",
      "trend_score": 85,
      "trending_reasons": ["Innovative features", "High search popularity"],
      "topics_and_keywords": ["smart_gadget", "desk_setup"],
      "recommended_action": "download"
    }
    ```
    """
    parsed = clean_and_parse_deepseek_json(raw_response)
    assert parsed["detected_subcategory"] == "Smart Technology"
    assert parsed["trend_score"] == 85
    assert parsed["recommended_action"] == "download"


def test_validate_tech_analysis_schema_valid():
    valid_data = {
        "summary": "This is a cool desk gadget.",
        "detected_subcategory": "Smart Technology",
        "trend_score": 92,
        "trending_reasons": ["Very engaging uploader content", "Futuristic design"],
        "topics_and_keywords": ["smart_home", "decor"],
        "recommended_action": "download"
    }
    validated = validate_tech_analysis_schema(valid_data)
    assert validated["summary"] == "This is a cool desk gadget."
    assert validated["detected_subcategory"] == "Smart Technology"
    assert validated["trend_score"] == 92
    assert validated["recommended_action"] == "download"


def test_validate_tech_analysis_schema_invalid():
    invalid_data = {
        "summary": None,
        "detected_subcategory": "Incorrect Subcategory Name",
        "trend_score": "not_an_int",
        "trending_reasons": "just a string instead of a list",
        "topics_and_keywords": None,
        "recommended_action": "INVALID_ACTION"
    }
    validated = validate_tech_analysis_schema(invalid_data)
    assert validated["detected_subcategory"] == "Other"
    assert validated["trend_score"] == 50
    assert isinstance(validated["trending_reasons"], list)
    assert validated["recommended_action"] == "skip"


def test_get_tech_analysis_fallback():
    metadata = {
        "title": "Unboxing a funny meme robot gadget #fail #comedy",
        "creator": "TechHumor",
        "views": 120000,
        "likes": 6000,
        "comments": 300
    }
    fallback = get_tech_analysis_fallback(metadata, "This robot just failed to fetch a beer and fell down.")
    assert fallback["detected_subcategory"] == "Funny Technology"
    assert fallback["trend_score"] > 50
    assert fallback["recommended_action"] in ["download", "skip"]


# 2. Deduplication Tests

def test_deduplicate_candidates():
    candidates = [
        VideoRecord(
            platform="tiktok",
            url="https://tiktok.com/video/111",
            creator="creator1",
            title="Desk setup upgrade manual custom build",
            publish_time="2026-08-02T00:00:00Z"
        ),
        VideoRecord(
            platform="tiktok",
            url="https://tiktok.com/video/111",  # Duplicate URL
            creator="creator1",
            title="Desk setup upgrade duplicate url",
            publish_time="2026-08-02T00:00:00Z"
        ),
        VideoRecord(
            platform="douyin",
            url="https://douyin.com/video/222",
            creator="creator1",  # Same creator + similar title
            title="Desk setup upgrade manual custom build",
            publish_time="2026-08-02T00:00:00Z"
        ),
        VideoRecord(
            platform="facebook",
            url="https://facebook.com/reel/333",
            creator="creator2",
            title="Futuristic levitating speaker review",
            publish_time="2026-08-02T00:00:00Z"
        )
    ]
    
    deduped = deduplicate_candidates(candidates)
    assert len(deduped) == 2
    urls = [c.url for c in deduped]
    assert "https://tiktok.com/video/111" in urls
    assert "https://facebook.com/reel/333" in urls


# 3. Integration Tests: Download Limit & Error Handling

@patch("agent.tech_workflow.search_tiktok")
@patch("agent.tech_workflow.search_douyin")
@patch("agent.tech_workflow.search_facebook_reels")
@patch("agent.tech_workflow.download_video")
@patch("agent.tech_workflow.save_video_record")
@patch("agent.tech_workflow.init_db")
def test_run_tech_workflow_integration(
    mock_db, mock_save, mock_download, mock_fb, mock_douyin, mock_tiktok
):
    # Distinct titles to prevent similarity deduplication
    mock_tiktok.return_value = [
        VideoRecord(platform="tiktok", url="https://tiktok.com/video/1", canonical_url="https://tiktok.com/video/1", creator="creator1", title="Levitating speaker review", publish_time="2026-08-02T00:00:00Z"),
        VideoRecord(platform="tiktok", url="https://tiktok.com/video/2", canonical_url="https://tiktok.com/video/2", creator="creator2", title="Hilarious code execution fail", publish_time="2026-08-02T00:00:00Z"),
        VideoRecord(platform="tiktok", url="https://tiktok.com/video/3", canonical_url="https://tiktok.com/video/3", creator="creator3", title="Leaked specifications for smart watch", publish_time="2026-08-02T00:00:00Z"),
    ]
    mock_douyin.return_value = [
        VideoRecord(platform="douyin", url="https://douyin.com/video/4", canonical_url="https://douyin.com/video/4", creator="creator4", title="DIY mechanical keyboard build guide", publish_time="2026-08-02T00:00:00Z"),
        VideoRecord(platform="douyin", url="https://douyin.com/video/5", canonical_url="https://douyin.com/video/5", creator="creator5", title="Autonomous AI smart robot dog plays fetch", publish_time="2026-08-02T00:00:00Z"),
        VideoRecord(platform="douyin", url="https://douyin.com/video/6", canonical_url="https://douyin.com/video/6", creator="creator6", title="Funny tech review of worst computer setup", publish_time="2026-08-02T00:00:00Z"),
    ]
    mock_fb.return_value = []
    
    # Mock downloads: video 2 fails, others succeed
    def download_side_effect(url, target_dir):
        if "video/2" in url:
            return {"status": "error", "error_message": "Network Timeout"}
        video_id = url.split("/")[-1]
        return {"status": "success", "local_path": f"downloads/video/{video_id}.mp4"}
    mock_download.side_effect = download_side_effect
    
    mock_save.return_value = True
    from agent.tech_workflow import run_tech_workflow
    
    with patch("agent.tech_workflow.search_tiktok", mock_tiktok), \
         patch("agent.tech_workflow.search_douyin", mock_douyin), \
         patch("agent.tech_workflow.search_facebook_reels", mock_fb), \
         patch("agent.tech_workflow.download_video", mock_download), \
         patch("agent.tech_workflow.is_already_downloaded", return_value=False), \
         patch("agent.tech_workflow.select_videos_via_hermes") as mock_sel:
         
        mock_sel.return_value = [
            {"canonical_url": r.url, "video_id": r.video_id, "title": r.title,
             "creator": r.creator, "subcategory": "smart_technology",
             "trend_score": 90, "selection_reason": "Cool smart features"}
            for r in mock_tiktok.return_value + mock_douyin.return_value
        ][:3]
        
        # Execute workflow with limit of 3 downloads
        summary = run_tech_workflow(target_downloads=3)
    
    # Verify:
    # 1. Total discovered counts
    assert summary["execution_status"] in ["SUCCESS", "PARTIAL_SUCCESS"]
    assert summary["unique_candidates"] > 0
    # 2. Download limit of 3 was strictly obeyed
    assert summary["downloaded_count"] == 3
    # 3. Download failure at video/2 did not abort subsequent processing
    downloaded_urls = [item["url"] for item in summary["downloaded_items"]]
    assert "https://tiktok.com/video/2" not in downloaded_urls
    assert "https://tiktok.com/video/1" in downloaded_urls
    assert "https://tiktok.com/video/3" in downloaded_urls
    assert "https://douyin.com/video/4" in downloaded_urls
