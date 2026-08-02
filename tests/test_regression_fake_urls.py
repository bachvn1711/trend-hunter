import pytest
from unittest.mock import Mock, patch
from pydantic import ValidationError
from agent.tech_models import VideoCandidate, VerifiedDownloadCandidate
from tools.hermes_selector import RankingResponse
from components.url_validator import resolve_and_validate_url
from agent.tech_workflow import run_tech_workflow

def test_regression_e2e_verified_urls():
    # Setup candidate repository/list
    candidates = [
        VideoCandidate(
            candidate_id="cand_1",
            platform="tiktok",
            source_url="https://www.tiktok.com/@alpha/video/1234567890123456789",
            discovered_at=Mock()
        ),
        VideoCandidate(
            candidate_id="cand_2",
            platform="tiktok",
            source_url="https://www.tiktok.com/@beta/video/3234567890123456789",
            discovered_at=Mock()
        )
    ]

    mock_llm_output = {
        "selected": [
            {
                "candidate_id": "cand_2",
                "trend_score": 90,
                "confidence": 0.9,
                "reason_codes": [
                    "HIGH_VIEW_VELOCITY"
                ]
            }
        ]
    }

    # Verify resolution uses source_url
    resp = RankingResponse.model_validate(mock_llm_output)
    
    # Resolve cand_2
    resolved_candidate = None
    for c in candidates:
        if c.candidate_id == resp.selected[0].candidate_id:
            resolved_candidate = c
            break

    assert resolved_candidate is not None
    assert resolved_candidate.source_url == "https://www.tiktok.com/@beta/video/3234567890123456789"
    
    # Syntactically validate
    val_res = resolve_and_validate_url(resolved_candidate.source_url)
    assert val_res.valid is True
    assert val_res.platform_video_id == "3234567890123456789"
    
    # Verify VerifiedDownloadCandidate construction
    verified = VerifiedDownloadCandidate(
        candidate_id=resolved_candidate.candidate_id,
        platform=resolved_candidate.platform,
        source_url=resolved_candidate.source_url,
        canonical_url=val_res.normalized_url or resolved_candidate.source_url,
        platform_video_id=val_res.platform_video_id
    )

    assert verified.canonical_url == "https://www.tiktok.com/@beta/video/3234567890123456789"
    assert verified.platform_video_id == "3234567890123456789"
    assert "video/2" not in verified.canonical_url


def test_llm_response_rejects_url_field_validation():
    # Hallucinated url field in LLM selected candidate should fail Pydantic validate
    with pytest.raises(ValidationError):
        RankingResponse.model_validate(
            {
                "selected": [
                    {
                        "candidate_id": "cand_2",
                        "url": "https://tiktok.com/video/2",
                        "trend_score": 90,
                        "confidence": 0.9,
                        "reason_codes": [
                            "HIGH_VIEW_VELOCITY"
                        ]
                    }
                ]
            }
        )
