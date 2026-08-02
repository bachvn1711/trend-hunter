import pytest
from unittest.mock import patch, MagicMock

import tools.download_manager as dm
from tools.download_manager import DownloadManager, DownloadItem, AI_MODE, EXCEL_MODE, CHANNEL_MODE
from tools.downloader import download_video as shared_download_video
from components.media_verifier import DownloadVerificationError
from config.settings import DEFAULT_EXCEL_PATH, CHANNEL_MAX_VIDEOS


def make_item(url, canonical=None, vid=None, platform="tiktok", mode=AI_MODE, **extra):
    return DownloadItem(
        mode=mode,
        original_url=url,
        platform=platform,
        platform_video_id=vid or "",
        canonical_url=canonical or url,
        extra=extra,
    )


def make_mp4(tmp_path, name="clip.mp4", size=150_000):
    p = tmp_path / name
    p.write_bytes(b"\x00" * size)
    return p


# ── Shared downloader reuse ───────────────────────────────────────────────────

def test_manager_reuses_the_shared_downloader():
    # The manager must call the SAME download_video used by the manual URL flow.
    assert dm.download_video is shared_download_video


# ── Deduplication ─────────────────────────────────────────────────────────────

def test_manager_deduplicates_by_canonical_url(tmp_path):
    dummy = make_mp4(tmp_path)
    items = [
        make_item("https://tiktok.com/@a/video/1111111111111111111"),
        make_item("https://www.tiktok.com/@a/video/1111111111111111111", canonical="https://tiktok.com/@a/video/1111111111111111111"),
    ]
    with patch("tools.download_manager.download_video",
               return_value={"status": "success", "local_path": str(dummy)}), \
         patch("tools.download_manager.verify_downloaded_media", return_value={}), \
         patch("tools.download_manager.is_already_downloaded", return_value=False), \
         patch("tools.download_manager.mark_downloaded"):
        result = DownloadManager(download_dir=str(tmp_path)).download(items)
    assert result["input_count"] == 2
    assert result["valid_count"] == 1
    assert result["duplicate_count"] == 1
    assert len(result["downloaded_items"]) == 1
    assert result["skipped_items"][0]["reason_code"] == "DUPLICATE"


def test_manager_deduplicates_by_platform_video_id(tmp_path):
    dummy = make_mp4(tmp_path)
    items = [
        make_item("https://www.tiktok.com/@a/video/1111111111111111111", vid="1111111111111111111"),
        make_item("https://www.douyin.com/video/1111111111111111111", platform="douyin", vid="1111111111111111111"),
    ]
    with patch("tools.download_manager.download_video",
               return_value={"status": "success", "local_path": str(dummy)}), \
         patch("tools.download_manager.verify_downloaded_media", return_value={}), \
         patch("tools.download_manager.is_already_downloaded", return_value=False), \
         patch("tools.download_manager.mark_downloaded"):
        result = DownloadManager(download_dir=str(tmp_path)).download(items)
    assert result["valid_count"] == 1
    assert result["duplicate_count"] == 1


# ── Media verification rejection ──────────────────────────────────────────────

@pytest.mark.parametrize("content", [
    b"<html><body>not a video</body></html>",
    b'{"error": "this is a json response, not a video"}',
])
def test_manager_rejects_non_media_content_and_cleans_up(tmp_path, content):
    dummy = make_mp4(tmp_path, size=150_000)
    items = [make_item("https://www.tiktok.com/@a/video/1111111111111111111")]
    with patch("tools.download_manager.download_video",
               return_value={"status": "success", "local_path": str(dummy)}), \
         patch("tools.download_manager.verify_downloaded_media",
               side_effect=DownloadVerificationError("FFPROBE_FAILED")), \
         patch("tools.download_manager.is_already_downloaded", return_value=False), \
         patch("tools.download_manager.mark_downloaded"):
        result = DownloadManager(download_dir=str(tmp_path)).download(items)
    assert result["downloaded_count"] == 0
    assert result["failed_count"] == 1
    assert result["status"] == "FAILED"
    assert "MEDIA_VERIFICATION_FAILED" in result["failed_items"][0]["error_message"]
    assert not dummy.exists()


def test_manager_rejects_tiny_thumbnail(tmp_path):
    dummy = make_mp4(tmp_path, size=1_000)
    items = [make_item("https://www.tiktok.com/@a/video/1111111111111111111")]
    with patch("tools.download_manager.download_video",
               return_value={"status": "success", "local_path": str(dummy)}), \
         patch("tools.download_manager.verify_downloaded_media",
               side_effect=DownloadVerificationError("OUTPUT_FILE_TOO_SMALL")), \
         patch("tools.download_manager.is_already_downloaded", return_value=False), \
         patch("tools.download_manager.mark_downloaded"):
        result = DownloadManager(download_dir=str(tmp_path)).download(items)
    assert result["failed_count"] == 1
    assert result["downloaded_count"] == 0


# ── Failure isolation & truthful status ───────────────────────────────────────

def test_manager_failure_does_not_abort_remaining_items(tmp_path):
    good = make_mp4(tmp_path, "good.mp4")
    items = [
        make_item("https://www.tiktok.com/@a/video/1111111111111111111"),
        make_item("https://www.tiktok.com/@b/video/2222222222222222222"),
    ]
    with patch("tools.download_manager.download_video") as mock_dl, \
         patch("tools.download_manager.verify_downloaded_media", return_value={}), \
         patch("tools.download_manager.is_already_downloaded", return_value=False), \
         patch("tools.download_manager.mark_downloaded"):
        def dl_side_effect(verified, target_dir):
            if "1111111111111111111" in verified.source_url:
                return {"status": "failed", "error_message": "Network error"}
            return {"status": "success", "local_path": str(good)}
        mock_dl.side_effect = dl_side_effect
        result = DownloadManager(download_dir=str(tmp_path)).download(items)
    assert result["download_attempted_count"] == 2
    assert result["downloaded_count"] == 1
    assert result["failed_count"] == 1
    assert result["status"] == "PARTIAL_SUCCESS"
    assert result["downloaded_items"][0]["platform_video_id"] == "2222222222222222222"


def test_manager_counters_and_status_all_succeed(tmp_path):
    dummy = make_mp4(tmp_path)
    items = [
        make_item("https://www.tiktok.com/@a/video/1111111111111111111"),
        make_item("https://www.tiktok.com/@b/video/2222222222222222222"),
    ]
    with patch("tools.download_manager.download_video",
               return_value={"status": "success", "local_path": str(dummy)}), \
         patch("tools.download_manager.verify_downloaded_media", return_value={}), \
         patch("tools.download_manager.is_already_downloaded", return_value=False), \
         patch("tools.download_manager.mark_downloaded"):
        result = DownloadManager(download_dir=str(tmp_path)).download(items)
    assert result["status"] == "SUCCESS"
    assert result["downloaded_count"] == 2
    assert result["failed_count"] == 0
    assert result["duplicate_count"] == 0


def test_manager_respects_download_limit(tmp_path):
    dummy = make_mp4(tmp_path)
    items = [
        make_item("https://www.tiktok.com/@a/video/1111111111111111111"),
        make_item("https://www.tiktok.com/@b/video/2222222222222222222"),
        make_item("https://www.tiktok.com/@c/video/3333333333333333333"),
    ]
    with patch("tools.download_manager.download_video",
               return_value={"status": "success", "local_path": str(dummy)}), \
         patch("tools.download_manager.verify_downloaded_media", return_value={}), \
         patch("tools.download_manager.is_already_downloaded", return_value=False), \
         patch("tools.download_manager.mark_downloaded"):
        result = DownloadManager(download_dir=str(tmp_path)).download(items, limit=2)
    assert result["downloaded_count"] == 2
    assert result["download_attempted_count"] == 2
    assert result["status"] == "SUCCESS"


# ── Channel URL validation & discovery ────────────────────────────────────────

def test_detect_platform():
    from tools.channel_discovery import detect_platform
    assert detect_platform("https://www.tiktok.com/@user") == "tiktok"
    assert detect_platform("https://www.douyin.com/user/abc") == "douyin"
    assert detect_platform("https://www.facebook.com/nike") == "facebook"
    assert detect_platform("https://example.com") is None


def test_is_channel_url_rejects_single_video_urls():
    from tools.channel_discovery import is_channel_url
    assert is_channel_url("https://www.tiktok.com/@tech_unboxed") is True
    assert is_channel_url("https://www.tiktok.com/@tech_unboxed/video/7399000000000000001") is False
    assert is_channel_url("https://www.douyin.com/user/abc") is True
    assert is_channel_url("https://www.douyin.com/video/7399000000000000001") is False
    assert is_channel_url("https://www.facebook.com/nike") is True
    assert is_channel_url("https://www.facebook.com/reel/123456789") is False
    assert is_channel_url("https://www.facebook.com/profile.php?id=100012345") is True


def test_extract_channel_id():
    from tools.channel_discovery import extract_channel_id
    assert extract_channel_id("https://www.tiktok.com/@tech_unboxed") == "tech_unboxed"
    assert extract_channel_id("https://www.facebook.com/profile.php?id=100012345") == "100012345"


def test_channel_discovery_caps_at_channel_max_videos():
    from tools.channel_discovery import discover_channel_videos

    fake_videos = [
        {
            "url": f"https://www.tiktok.com/@user/video/{1000000000000000000 + i}",
            "canonical_url": f"https://www.tiktok.com/@user/video/{1000000000000000000 + i}",
            "platform_video_id": str(1000000000000000000 + i),
            "title": f"clip {i}",
            "creator": "user",
        }
        for i in range(25)
    ]
    with patch("tools.channel_discovery._scrape_channel_videos", return_value=fake_videos), \
         patch("tools.channel_discovery.USE_MOCK_FALLBACK", False):
        discovery = discover_channel_videos(
            "https://www.tiktok.com/@user", max_videos=100
        )
    assert discovery["video_count"] == CHANNEL_MAX_VIDEOS
    assert len(discovery["videos"]) <= CHANNEL_MAX_VIDEOS


# ── Startup menu (main.py) ────────────────────────────────────────────────────

def test_startup_menu_excel_default_path(monkeypatch):
    import main
    answers = iter(["2", "", "n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr(main, "run_excel_import", MagicMock(return_value={
        "mode": "excel",
        "execution_status": "SUCCESS",
        "status": "SUCCESS",
        "valid_count": 1,
        "downloaded_count": 1,
        "failed_count": 0,
        "downloaded_items": [],
        "errors_logged": [],
        "skipped_items": [],
    }))
    with pytest.raises(SystemExit):
        main.main()
    main.run_excel_import.assert_called_once_with(DEFAULT_EXCEL_PATH)


def test_startup_menu_channel_selection(monkeypatch):
    import main
    answers = iter(["3", "https://www.tiktok.com/@user", "2", "n"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    fake_discovery = {
        "platform": "tiktok",
        "channel_url": "https://www.tiktok.com/@user",
        "channel_id": "user",
        "video_count": 3,
        "videos": [
            {"position": 1, "canonical_url": f"https://www.tiktok.com/@user/video/{1000000000000000001}", "title": "", "creator": "user"},
            {"position": 2, "canonical_url": f"https://www.tiktok.com/@user/video/{1000000000000000002}", "title": "", "creator": "user"},
            {"position": 3, "canonical_url": f"https://www.tiktok.com/@user/video/{1000000000000000003}", "title": "", "creator": "user"},
        ],
    }
    monkeypatch.setattr(main, "discover_channel_videos", MagicMock(return_value=fake_discovery))
    monkeypatch.setattr(main, "run_channel_download", MagicMock(return_value={
        "mode": "channel",
        "execution_status": "SUCCESS",
        "status": "SUCCESS",
        "valid_count": 2,
        "downloaded_count": 2,
        "failed_count": 0,
        "downloaded_items": [],
        "errors_logged": [],
        "skipped_items": [],
    }))
    with pytest.raises(SystemExit):
        main.main()
    main.run_channel_download.assert_called_once()
    call_kwargs = main.run_channel_download.call_args
    assert call_kwargs.kwargs["selected_count"] == 2
    assert call_kwargs.kwargs["videos"] == fake_discovery["videos"]
