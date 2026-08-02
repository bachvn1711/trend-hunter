"""
tests/test_tech_pipeline.py
---------------------------
Comprehensive tests for the URL-first two-stage Technology pipeline.

Tests cover:
  1–3.  URL normalisation
  4–5.  Video ID extraction
  6–8.  Three-tier deduplication
  9–13. LLM selection validation
  14.   Heuristic fallback when all Hermes retries fail
  15.   Exact 5 successful downloads (integration, all mocked)
  16.   Skip already-downloaded URLs on repeat run
  17.   Use backup candidate on download failure
  18.   Five unique metadata files pointing to five different canonical URLs
"""

import json
import os
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock, call

from database.models import VideoRecord
from tools.url_normalizer import normalize_url, extract_video_id
from tools.hermes_selector import (
    validate_selection,
    SelectionValidationError,
    heuristic_fallback_selection,
    select_videos_via_hermes,
)
from agent.tech_workflow import _deduplicate


# ── 1. normalize_url strips tracking params ───────────────────────────────────

def test_normalize_url_strips_utm_params():
    url = "https://www.tiktok.com/@creator/video/123?utm_source=copy&utm_medium=web"
    assert "utm_source" not in normalize_url(url)
    assert "utm_medium" not in normalize_url(url)


def test_normalize_url_strips_fbclid():
    url = "https://www.facebook.com/reel/456?fbclid=abc123&refer=share"
    result = normalize_url(url)
    assert "fbclid" not in result
    assert "refer" not in result


def test_normalize_url_strips_tiktok_session_params():
    url = (
        "https://www.tiktok.com/@bachhocce/video/7661977266578083090"
        "?is_from_webapp=1&sender_device=pc&web_id=7625866454038070805"
    )
    result = normalize_url(url)
    assert "is_from_webapp" not in result
    assert "sender_device" not in result
    assert "web_id" not in result
    # Canonical path is preserved
    assert "/video/7661977266578083090" in result


# ── 4. extract_video_id – TikTok and Facebook ─────────────────────────────────

def test_extract_video_id_tiktok():
    url = "https://www.tiktok.com/@some_creator/video/7399000000000000001"
    assert extract_video_id(url) == "7399000000000000001"


def test_extract_video_id_facebook_reel():
    url = "https://www.facebook.com/reel/8999000000000000003"
    assert extract_video_id(url) == "8999000000000000003"


# ── 6. Deduplication – canonical URL ─────────────────────────────────────────

def _make_record(**kwargs):
    defaults = dict(
        platform="tiktok",
        url="https://www.tiktok.com/@x/video/111",
        canonical_url="https://www.tiktok.com/@x/video/111",
        video_id="111",
        creator="creator_x",
        title="Unique title here",
        publish_time="2026-08-01T00:00:00Z",
    )
    defaults.update(kwargs)
    return VideoRecord(**defaults)


def test_deduplicate_by_canonical_url():
    records = [
        _make_record(url="https://tiktok.com/v/1", canonical_url="https://tiktok.com/v/1", video_id="1", title="Alpha gadget review"),
        _make_record(url="https://tiktok.com/v/1?utm_source=x", canonical_url="https://tiktok.com/v/1", video_id="1", title="Alpha gadget review copy"),  # same canonical
        _make_record(url="https://tiktok.com/v/2", canonical_url="https://tiktok.com/v/2", video_id="2", title="Beta smart speaker unboxing"),
    ]
    unique = _deduplicate(records)
    assert len(unique) == 2
    assert unique[0].canonical_url == "https://tiktok.com/v/1"
    assert unique[1].canonical_url == "https://tiktok.com/v/2"


def test_deduplicate_by_video_id():
    records = [
        _make_record(url="https://tiktok.com/v/100", canonical_url="https://tiktok.com/v/100", video_id="SAME_ID", title="Gadget tour 2026"),
        _make_record(url="https://douyin.com/v/100", canonical_url="https://douyin.com/v/100", video_id="SAME_ID", title="Complete gadget tour 2026"),  # different URL, same ID
        _make_record(url="https://facebook.com/reel/200", canonical_url="https://facebook.com/reel/200", video_id="DIFF_ID", title="Robot dog fails at stairs"),
    ]
    unique = _deduplicate(records)
    assert len(unique) == 2


def test_deduplicate_by_normalized_title_creator():
    records = [
        _make_record(url="https://tiktok.com/v/A", canonical_url="https://tiktok.com/v/A", video_id="A", creator="SamePerson", title="This robot can walk and talk now"),
        _make_record(url="https://facebook.com/reel/B", canonical_url="https://facebook.com/reel/B", video_id="B", creator="SamePerson", title="This robot can walk and talk now"),  # 100% similar
        _make_record(url="https://tiktok.com/v/C", canonical_url="https://tiktok.com/v/C", video_id="C", creator="DifferentPerson", title="AI gadgets for productivity boost"),
    ]
    unique = _deduplicate(records)
    assert len(unique) == 2


# ── 9. validate_selection – exact five ────────────────────────────────────────

def _make_selection(canonical_url, video_id, trend_score=80):
    return {
        "canonical_url": canonical_url,
        "video_id": video_id,
        "title": f"Video at {canonical_url}",
        "creator": "creator",
        "subcategory": "smart_technology",
        "trend_score": trend_score,
        "selection_reason": "High engagement.",
    }


def _candidate_urls(*urls):
    return set(urls)


def test_validate_selection_exact_five():
    urls = [f"https://tiktok.com/v/{i}" for i in range(5)]
    data = {"selected_videos": [_make_selection(u, str(i)) for i, u in enumerate(urls)]}
    result = validate_selection(data, set(urls), target_count=5)
    assert len(result) == 5


def test_validate_selection_rejects_wrong_count():
    urls = [f"https://tiktok.com/v/{i}" for i in range(4)]
    data = {"selected_videos": [_make_selection(u, str(i)) for i, u in enumerate(urls)]}
    with pytest.raises(SelectionValidationError, match="exactly 5"):
        validate_selection(data, set(urls), target_count=5)


def test_validate_selection_rejects_duplicate_url():
    url = "https://tiktok.com/v/SAME"
    candidate_urls = {url, "https://tiktok.com/v/A", "https://tiktok.com/v/B",
                      "https://tiktok.com/v/C", "https://tiktok.com/v/D"}
    data = {"selected_videos": [
        _make_selection(url, "ID1"),
        _make_selection(url, "ID2"),  # duplicate URL
        _make_selection("https://tiktok.com/v/A", "ID3"),
        _make_selection("https://tiktok.com/v/B", "ID4"),
        _make_selection("https://tiktok.com/v/C", "ID5"),
    ]}
    with pytest.raises(SelectionValidationError, match="Duplicate canonical_url"):
        validate_selection(data, candidate_urls)


def test_validate_selection_rejects_url_not_in_candidates():
    candidate_urls = {f"https://tiktok.com/v/{i}" for i in range(5)}
    data = {"selected_videos": [
        _make_selection(f"https://tiktok.com/v/{i}", str(i)) for i in range(4)
    ] + [_make_selection("https://invented.com/v/FAKE", "FAKE")]}
    with pytest.raises(SelectionValidationError, match="not in candidate pool"):
        validate_selection(data, candidate_urls)


def test_validate_selection_rejects_bad_score():
    urls = [f"https://tiktok.com/v/{i}" for i in range(5)]
    data = {"selected_videos": [
        _make_selection(urls[0], "0", trend_score=150),  # out of range
        *[_make_selection(urls[i], str(i)) for i in range(1, 5)],
    ]}
    with pytest.raises(SelectionValidationError, match="out of range"):
        validate_selection(data, set(urls))


# ── 14. Heuristic fallback when all Hermes retries fail ───────────────────────

def test_hermes_selector_fallback_on_repeated_failure():
    candidates = [
        {
            "canonical_url": f"https://tiktok.com/v/{i}",
            "video_id": str(i),
            "title": f"Funny gadget fails #{i}",
            "creator": f"creator_{i}",
            "platform": "tiktok",
            "views": (i + 1) * 100000,
            "likes": (i + 1) * 5000,
            "comments": (i + 1) * 500,
            "shares": (i + 1) * 200,
            "engagement_rate": 7.5 + i * 0.1,
            "publish_time": "2026-08-01T00:00:00Z",
        }
        for i in range(10)
    ]

    with patch("tools.local_llm.query_hermes_llm", side_effect=Exception("endpoint down")):
        selections = select_videos_via_hermes(candidates, target_count=5, retry_limit=2)

    assert len(selections) == 5
    # All selected URLs must come from the candidate pool
    candidate_urls = {c["canonical_url"] for c in candidates}
    for s in selections:
        assert s["canonical_url"] in candidate_urls
    # No duplicates
    selected_urls = [s["canonical_url"] for s in selections]
    assert len(selected_urls) == len(set(selected_urls))


# ── 15. Integration: downloads exactly five (all mocked) ─────────────────────



# Build 22 unique mock records with distinct canonical_url and meaningfully different titles

_DIVERSE_TITLES = [
    "Mind-blowing AI translation earbud real-time test",
    "Smart fridge ordered groceries at 3am prank fail",
    "iPhone shortcuts that feel illegal to know productivity hacks",
    "Robot dog falls down stairs spectacularly funny",
    "Automated morning routine changed my life smart home",
    "Folding phone six month honest review battery life",
    "AI interior design apartment makeover in 10 seconds",
    "Budget thermal camera for phone reveals heat leaks",
    "Minimalist desk gadgets monitor riser setup tour",
    "Smart mug Bluetooth temperature control coffee review",
    "Kids set parental controls on mom phone funny",
    "Voice controlled curtains automated morning reveal",
    "Magnetic levitating speaker Douyin tech review",
    "Smart home tour full automation face unlock curtains",
    "Power bank plugged in wrong way embarrassing fail",
    "Vision Pro honest review after three months usage",
    "Five AI productivity tools for office workers efficiency",
    "Huawei smartwatch heart rate accuracy medical comparison",
    "Mechanical keyboard too loud kicked from voice chat",
    "iPad only workflow three months productivity reflections",
    "Budget Bluetooth earphone comparison five models test",
    "Funny smart doorbell caught raccoon and delivery fail",
]


def _make_mock_record(i):
    url = f"https://www.tiktok.com/@creator{i}/video/740000000000000{i:04d}"
    return VideoRecord(
        platform="tiktok",
        url=url,
        canonical_url=url,          # pre-set so _deduplicate can use tier-1
        video_id=f"740000000000000{i:04d}",
        creator=f"creator_{i}",
        title=_DIVERSE_TITLES[i % len(_DIVERSE_TITLES)],
        publish_time="2026-08-01T00:00:00Z",
        views=(i + 1) * 200000,
        likes=(i + 1) * 10000,
        comments=(i + 1) * 500,
        shares=(i + 1) * 300,
        engagement_rate=7.5 + i * 0.2,
    )


_MOCK_RECORDS = [_make_mock_record(i) for i in range(22)]


def _download_side_effect(url, target_dir):
    video_id = url.split("/")[-1]
    return {
        "status": "success",
        "local_path": str(Path(target_dir) / f"{video_id}.mp4"),
        "metadata": {"title": f"Video {video_id}", "creator": "creator", "views": 100000,
                     "likes": 5000, "comments": 200, "shares": 100, "upload_date": "20260801"},
    }


@patch("agent.tech_workflow.search_tiktok")
@patch("agent.tech_workflow.search_douyin")
@patch("agent.tech_workflow.search_facebook_reels")
@patch("agent.tech_workflow.select_videos_via_hermes")
@patch("agent.tech_workflow.download_video")
@patch("agent.tech_workflow.save_video_record", return_value=True)
@patch("agent.tech_workflow.is_already_downloaded", return_value=False)
@patch("agent.tech_workflow.mark_downloaded", return_value=True)
@patch("agent.tech_workflow._write_metadata_file", return_value="/fake/path.json")
def test_run_tech_workflow_downloads_exactly_five(
    mock_meta, mock_mark, mock_history, mock_save,
    mock_download, mock_select, mock_fb, mock_douyin, mock_tiktok,
):
    mock_tiktok.return_value = _MOCK_RECORDS[:8]
    mock_douyin.return_value = _MOCK_RECORDS[8:16]
    mock_fb.return_value = _MOCK_RECORDS[16:22]

    mock_select.return_value = [
        {"canonical_url": r.url, "video_id": r.video_id, "title": r.title,
         "creator": r.creator, "subcategory": "smart_technology",
         "trend_score": 85, "selection_reason": "Top pick."}
        for r in _MOCK_RECORDS[:5]
    ]
    mock_download.side_effect = _download_side_effect

    from agent.tech_workflow import run_tech_workflow
    summary = run_tech_workflow(target_downloads=5)

    assert summary["downloaded_count"] == 5
    assert len(summary["downloaded_items"]) == 5
    # All canonical URLs are distinct
    downloaded_urls = [item["canonical_url"] for item in summary["downloaded_items"]]
    assert len(downloaded_urls) == len(set(downloaded_urls))


# ── 16. Skip already-downloaded URLs on repeat run ───────────────────────────

@patch("agent.tech_workflow.search_tiktok")
@patch("agent.tech_workflow.search_douyin")
@patch("agent.tech_workflow.search_facebook_reels")
@patch("agent.tech_workflow.select_videos_via_hermes")
@patch("agent.tech_workflow.download_video")
@patch("agent.tech_workflow.save_video_record", return_value=True)
@patch("agent.tech_workflow.is_already_downloaded")
@patch("agent.tech_workflow.mark_downloaded", return_value=True)
@patch("agent.tech_workflow._write_metadata_file", return_value="/fake/path.json")
def test_run_tech_workflow_skips_already_downloaded(
    mock_meta, mock_mark, mock_history, mock_save,
    mock_download, mock_select, mock_fb, mock_douyin, mock_tiktok,
):
    mock_tiktok.return_value = _MOCK_RECORDS[:8]
    mock_douyin.return_value = _MOCK_RECORDS[8:16]
    mock_fb.return_value = _MOCK_RECORDS[16:22]

    # First 3 selected URLs are already downloaded; next 2 are fresh
    already_done = {r.url for r in _MOCK_RECORDS[:3]}

    mock_select.return_value = [
        {"canonical_url": r.url, "video_id": r.video_id, "title": r.title,
         "creator": r.creator, "subcategory": "smart_technology",
         "trend_score": 80, "selection_reason": "Top pick."}
        for r in _MOCK_RECORDS[:5]
    ]

    def history_check(canonical_url, video_id=None):
        return canonical_url in already_done

    mock_history.side_effect = history_check
    mock_download.side_effect = _download_side_effect

    from agent.tech_workflow import run_tech_workflow
    summary = run_tech_workflow(target_downloads=5)

    # Skipped 3, then fell through to backup candidates for remaining 2
    # download_video should NOT have been called for the 3 already-downloaded URLs
    called_urls = {c.args[0] for c in mock_download.call_args_list}
    for done_url in already_done:
        assert done_url not in called_urls


# ── 17. Backup candidate selected on download failure ─────────────────────────

@patch("agent.tech_workflow.search_tiktok")
@patch("agent.tech_workflow.search_douyin")
@patch("agent.tech_workflow.search_facebook_reels")
@patch("agent.tech_workflow.select_videos_via_hermes")
@patch("agent.tech_workflow.download_video")
@patch("agent.tech_workflow.save_video_record", return_value=True)
@patch("agent.tech_workflow.is_already_downloaded", return_value=False)
@patch("agent.tech_workflow.mark_downloaded", return_value=True)
@patch("agent.tech_workflow._write_metadata_file", return_value="/fake/path.json")
def test_run_tech_workflow_uses_backup_on_download_failure(
    mock_meta, mock_mark, mock_history, mock_save,
    mock_download, mock_select, mock_fb, mock_douyin, mock_tiktok,
):
    mock_tiktok.return_value = _MOCK_RECORDS[:8]
    mock_douyin.return_value = _MOCK_RECORDS[8:16]
    mock_fb.return_value = _MOCK_RECORDS[16:22]

    mock_select.return_value = [
        {"canonical_url": r.url, "video_id": r.video_id, "title": r.title,
         "creator": r.creator, "subcategory": "smart_technology",
         "trend_score": 80, "selection_reason": "Top pick."}
        for r in _MOCK_RECORDS[:5]
    ]

    fail_url = _MOCK_RECORDS[2].url

    def download_side_effect(url, target_dir):
        if url == fail_url:
            return {"status": "failed", "error_message": "Network timeout"}
        return _download_side_effect(url, target_dir)

    mock_download.side_effect = download_side_effect

    from agent.tech_workflow import run_tech_workflow
    summary = run_tech_workflow(target_downloads=5)

    # Despite one failure the pipeline uses a backup candidate to reach exactly 5
    assert summary["downloaded_count"] == 5, (
        f"Expected 5 downloads, got {summary['downloaded_count']}. "
        f"Errors: {summary['errors_logged']}"
    )
    # The failed URL must not appear in the downloaded items list
    downloaded_urls = [item["canonical_url"] for item in summary["downloaded_items"]]
    assert fail_url not in downloaded_urls


# ── 18. Five unique metadata files with distinct canonical URLs ───────────────

@patch("agent.tech_workflow.search_tiktok")
@patch("agent.tech_workflow.search_douyin")
@patch("agent.tech_workflow.search_facebook_reels")
@patch("agent.tech_workflow.select_videos_via_hermes")
@patch("agent.tech_workflow.download_video")
@patch("agent.tech_workflow.save_video_record", return_value=True)
@patch("agent.tech_workflow.is_already_downloaded", return_value=False)
@patch("agent.tech_workflow.mark_downloaded", return_value=True)
def test_run_tech_workflow_five_unique_metadata_files(
    mock_mark, mock_history, mock_save, mock_download,
    mock_select, mock_fb, mock_douyin, mock_tiktok, tmp_path,
):
    """
    Verifies that each successful download produces a metadata JSON file
    and that the five files reference five distinct canonical_url values.
    """
    mock_tiktok.return_value = _MOCK_RECORDS[:8]
    mock_douyin.return_value = _MOCK_RECORDS[8:16]
    mock_fb.return_value = _MOCK_RECORDS[16:22]

    mock_select.return_value = [
        {"canonical_url": r.url, "video_id": r.video_id, "title": r.title,
         "creator": r.creator, "subcategory": "smart_technology",
         "trend_score": 85, "selection_reason": "Top pick."}
        for r in _MOCK_RECORDS[:5]
    ]

    def download_and_write(url, target_dir):
        video_id = url.split("/")[-1]
        mp4_path = tmp_path / f"{video_id}.mp4"
        mp4_path.write_bytes(b"fake")
        return {
            "status": "success",
            "local_path": str(mp4_path),
            "metadata": {"title": f"Video {video_id}", "creator": "creator",
                         "views": 100000, "likes": 5000, "comments": 200,
                         "shares": 100, "upload_date": "20260801"},
        }

    mock_download.side_effect = download_and_write

    # Patch DOWNLOAD_DIR to tmp_path so JSON files are written there
    with patch("agent.tech_workflow.DOWNLOAD_DIR", tmp_path):
        from agent.tech_workflow import run_tech_workflow
        summary = run_tech_workflow(target_downloads=5)

    json_files = list(tmp_path.glob("*.json"))
    assert len(json_files) == 5

    seen_canonical_urls = set()
    for jf in json_files:
        data = json.loads(jf.read_text(encoding="utf-8"))
        seen_canonical_urls.add(data["canonical_url"])

    assert len(seen_canonical_urls) == 5
