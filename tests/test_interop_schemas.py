import pytest
from pydantic import ValidationError

from dlp.schemas.interop import CheckRequest


def test_fragment_order():
    result = CheckRequest(
        request_id="req-001",
        fragments=[
            {"id": "f1", "text": "First"},
            {"id": "f2", "text": "Second"},
        ],
    )
    assert [f.id for f in result.fragments] == ["f1", "f2"]


def test_empty_fragments():
    with pytest.raises(ValidationError):
        CheckRequest(request_id="req-001", fragments=[])


def test_duplicate_ids():
    with pytest.raises(ValidationError):
        CheckRequest(
            request_id="req-001",
            fragments=[
                {"id": "f1", "text": "First"},
                {"id": "f1", "text": "Second"},
            ],
        )


def test_invalid_text():
    with pytest.raises(ValidationError):
        CheckRequest(
            request_id="req-001",
            fragments=[{"id": "f1", "text": 123}],
        )
