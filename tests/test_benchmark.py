import pytest
from google.genai.errors import APIError

from eval import run_eval
from src import crag


def quota_error(period):
    return APIError(
        429,
        {
            "error": {
                "code": 429,
                "message": "quota exceeded",
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {"violations": [{"quotaId": period}]},
                    {"retryDelay": "80s"},
                ],
            }
        },
    )


def test_stop_on_daily_limit(monkeypatch):
    def exhausted(*args):
        raise quota_error("RequestsPerDayPerProjectPerModel-FreeTier")

    monkeypatch.setattr(crag, "grade", exhausted)
    monkeypatch.setattr(
        run_eval.time, "sleep", lambda _: pytest.fail("unexpected retry")
    )
    with pytest.raises(run_eval.BenchmarkPaused, match="Daily"):
        run_eval.grade_with_retry(None, "", [], 0)


def test_wait_for_minute_limit(monkeypatch):
    delays = []
    attempts = []

    def busy(*args):
        attempts.append(1)
        if len(attempts) == 1:
            raise quota_error("RequestsPerMinute")
        return crag.Grade(status="INSUFFICIENT")

    monkeypatch.setattr(crag, "grade", busy)
    monkeypatch.setattr(run_eval.time, "sleep", delays.append)
    result = run_eval.grade_with_retry(None, "", [], 0)
    assert result.status == "INSUFFICIENT" and delays == [81]


def test_model_failure_is_not_abstention(monkeypatch):
    def invalid(*args):
        raise ValueError("invalid JSON")

    monkeypatch.setattr(crag, "grade", invalid)
    with pytest.raises(run_eval.BenchmarkPaused, match="ValueError"):
        run_eval.grade_with_retry(None, "", [], 0)
