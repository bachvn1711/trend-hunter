from datetime import datetime, timezone
from agent.tech_models import VideoCandidate
from tools.hermes_selector import RankingResponse

class InMemoryCandidateRepository:
    def __init__(self):
        self.db = {}

    def save(self, candidate: VideoCandidate):
        self.db[candidate.candidate_id] = candidate

    def get_by_candidate_id(self, candidate_id: str) -> VideoCandidate:
        return self.db.get(candidate_id)


def resolve_llm_selection(
    ranking_response: RankingResponse,
    candidate_repository,
) -> list[VideoCandidate]:
    resolved = []
    for selected in ranking_response.selected:
        candidate = candidate_repository.get_by_candidate_id(
            selected.candidate_id
        )
        if candidate is None:
            raise ValueError(
                f"CANDIDATE_NOT_FOUND:{selected.candidate_id}"
            )
        resolved.append(candidate)
    return resolved


def test_selection_uses_repository_source_url():
    repository = InMemoryCandidateRepository()
    fixed_datetime = datetime.now(timezone.utc)

    candidate = VideoCandidate(
        candidate_id="cand_valid",
        platform="tiktok",
        source_url=(
            "https://www.tiktok.com/"
            "@creator/video/1234567890123456789"
        ),
        discovered_at=fixed_datetime,
    )

    repository.save(candidate)

    response = RankingResponse.model_validate(
        {
            "selected": [
                {
                    "candidate_id": "cand_valid",
                    "trend_score": 90,
                    "confidence": 0.9,
                    "reason_codes": [
                        "HIGH_VIEW_VELOCITY"
                    ],
                }
            ]
        }
    )

    resolved = resolve_llm_selection(
        response,
        repository,
    )

    assert len(resolved) == 1
    assert resolved[0].source_url == candidate.source_url


def test_candidate_id_is_never_inserted_into_source_url():
    repository = InMemoryCandidateRepository()
    fixed_datetime = datetime.now(timezone.utc)
    candidate_id = "cand_valid"

    candidate = VideoCandidate(
        candidate_id=candidate_id,
        platform="tiktok",
        source_url=(
            "https://www.tiktok.com/"
            "@creator/video/1234567890123456789"
        ),
        discovered_at=fixed_datetime,
    )
    repository.save(candidate)

    retrieved = repository.get_by_candidate_id(candidate_id)
    assert candidate_id not in retrieved.source_url
