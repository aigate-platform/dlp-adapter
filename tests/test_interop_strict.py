import pytest
from pydantic import ValidationError
from dlp.schemas.interop import CheckResult, Incident


def valid_result():
    return {
        "request_id": "test-1",
        "status": "done",
        "verdict": "allow",
        "fragments": [
            {"id": "1", "text": "Safe text"}
        ],
        "incident": {
            "detected": False,
            "entity_counts": {}
        }
    }


def test_valid_result():
    assert CheckResult.model_validate(
        valid_result()
    ).status == "done"


def test_missing_status():
    data = valid_result()
    del data["status"]

    with pytest.raises(ValidationError):
        CheckResult.model_validate(data)


def test_invalid_status():
    data = valid_result()
    data["status"] = "unknown"

    with pytest.raises(ValidationError):
        CheckResult.model_validate(data)


@pytest.mark.parametrize("count", [-1, "2", True, 1.5])
def test_invalid_entity_count(count):
    with pytest.raises(ValidationError):
        Incident(
            detected=True,
            entity_counts={"EMAIL": count}
        )


def test_invalid_detected():
    with pytest.raises(ValidationError):
        Incident(
            detected="true",
            entity_counts={}
        )
