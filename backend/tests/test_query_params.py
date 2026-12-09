import uuid

import pytest

from config.query_params import parse_uuid

VALID = "8f14e45f-ceea-467a-9575-1f7b7c6f1a2b"


def test_parse_uuid_accepts_the_hyphenated_form():
    assert parse_uuid(VALID) == uuid.UUID(VALID)


def test_parse_uuid_accepts_uppercase():
    assert parse_uuid(VALID.upper()) == uuid.UUID(VALID)


@pytest.mark.parametrize(
    "value",
    [VALID.replace("-", ""), "{" + VALID + "}", "urn:uuid:" + VALID, "not-a-uuid", "", VALID + "0"],
)
def test_parse_uuid_rejects_other_forms(value):
    assert parse_uuid(value) is None
