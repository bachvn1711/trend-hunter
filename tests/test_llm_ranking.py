import pytest
from pydantic import ValidationError
from tools.hermes_selector import RankingResponse, validate_selected_candidate_ids, SelectionValidationError

def test_llm_selection_must_reference_existing_candidate():
    response = RankingResponse.model_validate(
        {
            "selected": [
                {
                    "candidate_id": "cand_unknown",
                    "trend_score": 90,
                    "confidence": 0.9,
                    "reason_codes": [
                        "HIGH_VIEW_VELOCITY"
                    ],
                }
            ]
        }
    )

    with pytest.raises(
        SelectionValidationError,
        match="LLM_UNKNOWN_CANDIDATE_ID",
    ):
        validate_selected_candidate_ids(
            response,
            {"cand_valid"},
        )


@pytest.mark.parametrize("score", [-1, 101, 999])
def test_rejects_invalid_trend_score(score):
    with pytest.raises(ValidationError):
        RankingResponse.model_validate(
            {
                "selected": [
                    {
                        "candidate_id": "cand_valid",
                        "trend_score": score,
                        "confidence": 0.8,
                        "reason_codes": [
                            "TOPIC_RELEVANT"
                        ],
                    }
                ]
            }
        )


def test_llm_response_rejects_url_field():
    with pytest.raises(ValidationError):
        RankingResponse.model_validate(
            {
                "selected": [
                    {
                        "candidate_id": "cand_valid",
                        "url": "https://tiktok.com/video/2",
                        "trend_score": 90,
                        "confidence": 0.8,
                        "reason_codes": [
                            "TOPIC_RELEVANT"
                        ],
                    }
                ]
            }
        )
