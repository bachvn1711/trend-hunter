import pytest
from components.url_validator import resolve_and_validate_url

@pytest.mark.parametrize(
    "url",
    [
        "https://tiktok.com/video/1",
        "https://tiktok.com/video/2",
        "https://tiktok.com/video/999",
        "https://www.tiktok.com/video/4",
        "https://tiktok.com/video/cand_abc",
    ],
)
def test_rejects_fake_tiktok_urls(url):
    result = resolve_and_validate_url(url)
    assert result.valid is False
    assert result.reason_code == "INVALID_TIKTOK_VIDEO_PATH"


@pytest.mark.parametrize(
    "url",
    [
        "https://douyin.com/video/1",
        "https://douyin.com/video/4",
        "https://www.douyin.com/video/cand_abc",
    ],
)
def test_rejects_fake_douyin_urls(url):
    result = resolve_and_validate_url(url)
    assert result.valid is False
    assert result.reason_code == "INVALID_DOUYIN_VIDEO_PATH"


def test_accepts_structurally_valid_tiktok_url():
    url = (
        "https://www.tiktok.com/"
        "@creator/video/1234567890123456789"
    )
    result = resolve_and_validate_url(url)
    assert result.valid is True
    assert result.platform == "tiktok"
    assert result.platform_video_id == "1234567890123456789"


def test_rejects_unsupported_domain():
    result = resolve_and_validate_url(
        "https://example.com/video/1234567890123456789"
    )
    assert result.valid is False
    assert result.reason_code == "UNSUPPORTED_DOMAIN"
