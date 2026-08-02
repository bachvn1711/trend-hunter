import json
import subprocess
import pytest
from unittest.mock import patch, MagicMock
from components.media_verifier import verify_downloaded_media, DownloadVerificationError

def test_media_verification_rejects_missing_file(tmp_path):
    missing = tmp_path / "missing.mp4"

    with pytest.raises(
        DownloadVerificationError,
        match="OUTPUT_FILE_NOT_FOUND",
    ):
        verify_downloaded_media(str(missing))


def test_media_verification_rejects_tiny_file(tmp_path):
    path = tmp_path / "tiny.mp4"
    path.write_bytes(b"not a video")

    with pytest.raises(
        DownloadVerificationError,
        match="OUTPUT_FILE_TOO_SMALL",
    ):
        verify_downloaded_media(str(path))


@patch("subprocess.run")
def test_media_verification_success(mock_run, tmp_path):
    video = tmp_path / "valid.mp4"
    video.write_bytes(b"a" * 150000) # > 100KB

    mock_stdout = {
        "streams": [{"codec_type": "video", "codec_name": "h264"}],
        "format": {"duration": "15.5"}
    }
    
    mock_res = MagicMock()
    mock_res.stdout = json.dumps(mock_stdout)
    mock_run.return_value = mock_res

    res = verify_downloaded_media(str(video))
    assert res == mock_stdout


@patch("subprocess.run")
def test_media_verification_no_video_stream(mock_run, tmp_path):
    video = tmp_path / "valid.mp4"
    video.write_bytes(b"a" * 150000)

    mock_stdout = {
        "streams": [{"codec_type": "audio", "codec_name": "aac"}],
        "format": {"duration": "15.5"}
    }
    
    mock_res = MagicMock()
    mock_res.stdout = json.dumps(mock_stdout)
    mock_run.return_value = mock_res

    with pytest.raises(DownloadVerificationError, match="VIDEO_STREAM_MISSING"):
        verify_downloaded_media(str(video))


@patch("subprocess.run")
def test_media_verification_zero_duration(mock_run, tmp_path):
    video = tmp_path / "valid.mp4"
    video.write_bytes(b"a" * 150000)

    mock_stdout = {
        "streams": [{"codec_type": "video"}],
        "format": {"duration": "0.0"}
    }
    
    mock_res = MagicMock()
    mock_res.stdout = json.dumps(mock_stdout)
    mock_run.return_value = mock_res

    with pytest.raises(DownloadVerificationError, match="INVALID_VIDEO_DURATION"):
        verify_downloaded_media(str(video))


@patch("subprocess.run")
def test_media_verification_timeout(mock_run, tmp_path):
    video = tmp_path / "valid.mp4"
    video.write_bytes(b"a" * 150000)

    mock_run.side_effect = subprocess.TimeoutExpired(cmd="ffprobe", timeout=30)

    with pytest.raises(DownloadVerificationError, match="FFPROBE_TIMEOUT"):
        verify_downloaded_media(str(video))


@patch("subprocess.run")
def test_media_verification_ffprobe_failed(mock_run, tmp_path):
    video = tmp_path / "valid.mp4"
    video.write_bytes(b"a" * 150000)

    mock_run.side_effect = subprocess.CalledProcessError(returncode=1, cmd="ffprobe")

    with pytest.raises(DownloadVerificationError, match="FFPROBE_FAILED"):
        verify_downloaded_media(str(video))
