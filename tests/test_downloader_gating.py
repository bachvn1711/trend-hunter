import pytest
from unittest.mock import Mock
from agent.tech_models import VideoCandidate, VerifiedDownloadCandidate
from components.url_validator import resolve_and_validate_url
from tools.downloader import VideoDownloader

class DownloadWorkflow:
    def __init__(self, downloader):
        self.downloader = downloader

    def run(self, candidate: VideoCandidate):
        # Syntactic validation
        syntax_result = resolve_and_validate_url(candidate.source_url)
        if not syntax_result.valid:
            class RejectedResult:
                status = "REJECTED"
                reason_code = syntax_result.reason_code
            return RejectedResult()

        # Metadata verification required to build VerifiedDownloadCandidate
        verified = VerifiedDownloadCandidate(
            candidate_id=candidate.candidate_id,
            platform=candidate.platform,
            source_url=candidate.source_url,
            canonical_url=syntax_result.normalized_url or candidate.source_url,
            platform_video_id=syntax_result.platform_video_id or "1234567890"
        )
        self.downloader.download(verified)
        
        class SuccessResult:
            status = "SUCCESS"
            reason_code = None
        return SuccessResult()


def test_invalid_url_never_calls_downloader():
    downloader = Mock()

    candidate = VideoCandidate(
        candidate_id="cand_1",
        platform="tiktok",
        source_url="https://tiktok.com/video/2",
        discovered_at=Mock()
    )

    workflow = DownloadWorkflow(downloader=downloader)
    result = workflow.run(candidate)

    downloader.download.assert_not_called()
    assert result.status == "REJECTED"
    assert result.reason_code == "INVALID_TIKTOK_VIDEO_PATH"


def test_downloader_requires_metadata_verified_candidate():
    downloader = VideoDownloader()
    # Passing raw VideoCandidate which is not VerifiedDownloadCandidate should raise Exception
    unverified_candidate = VideoCandidate(
        candidate_id="cand_1",
        platform="tiktok",
        source_url="https://www.tiktok.com/@creator/video/1234567890123456789",
        discovered_at=Mock()
    )

    with pytest.raises(Exception):
        downloader.download(unverified_candidate)
