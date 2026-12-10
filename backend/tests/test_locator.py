"""위치 종류와 검증기(library/formats/locator.py). 정본은 ERD 2.2절 위치 종류 표와 시스템 아키텍처 2.1절이다."""

import re

import pytest
from django.db import connection

from library.formats import locator

PAGE = {"kind": "page", "page": 2, "para": 1, "bbox": {"x0": 72.0, "y0": 120.5, "x1": 523.0, "y1": 148.0}}
HEADING = {"kind": "heading", "path": ["1. 구매 승인", "1.2 승인 한도"], "para": 3}
SHEET_RANGE = {"kind": "sheet_range", "sheet": "Sheet1", "range": "A26:F50"}
SLIDE = {"kind": "slide", "slide": 4}
LINE = {"kind": "line", "start": 12, "end": 18}


def test_there_are_exactly_five_locator_kinds():
    assert set(locator.LOCATOR_KINDS) == {"page", "heading", "sheet_range", "slide", "line"}
    assert len(locator.LOCATOR_KINDS) == 5


@pytest.mark.parametrize("value", [PAGE, HEADING, SHEET_RANGE, SLIDE, LINE])
def test_the_erd_examples_are_valid(value):
    locator.validate_locator(value)


def test_page_bbox_is_optional():
    locator.validate_locator({"kind": "page", "page": 1, "para": 1})


def test_heading_path_may_be_empty_for_text_before_the_first_heading():
    locator.validate_locator({"kind": "heading", "path": [], "para": 1})


@pytest.mark.parametrize(
    "value",
    [
        None,
        "page",
        [],
        {},
        {"kind": "paragraph", "page": 1},
        {"kind": "page", "page": 0, "para": 1},
        {"kind": "page", "page": 1, "para": 0},
        {"kind": "page", "page": True, "para": 1},
        {"kind": "page", "page": 1.5, "para": 1},
        {"kind": "page", "page": 1},
        {"kind": "page", "page": 1, "para": 1, "bbox": {"x0": 1, "y0": 2, "x1": 3}},
        {"kind": "page", "page": 1, "para": 1, "bbox": {"x0": 9, "y0": 2, "x1": 3, "y1": 4}},
        {"kind": "page", "page": 1, "para": 1, "bbox": {"x0": 1, "y0": 9, "x1": 3, "y1": 4}},
        {"kind": "page", "page": 1, "para": 1, "bbox": {"x0": 1, "y0": 2, "x1": 3, "y1": 4, "z": 5}},
        {"kind": "page", "page": 1, "para": 1, "unknown": 1},
        {"kind": "heading", "path": "1. 구매", "para": 1},
        {"kind": "heading", "path": [1], "para": 1},
        {"kind": "heading", "path": [""], "para": 1},
        {"kind": "heading", "path": [], "para": 0},
        {"kind": "sheet_range", "sheet": "", "range": "A1"},
        {"kind": "sheet_range", "sheet": "S", "range": "not a range"},
        {"kind": "slide", "slide": 0},
        {"kind": "line", "start": 0, "end": 3},
        {"kind": "line", "start": 5, "end": 4},
    ],
)
def test_invalid_locators_are_rejected(value):
    with pytest.raises(locator.InvalidLocator):
        locator.validate_locator(value)


def test_the_validator_covers_every_kind():
    assert set(locator.VALIDATORS) == set(locator.LOCATOR_KINDS)


def test_anchor_is_the_same_text_for_equal_locators_whatever_the_key_order():
    shuffled = {"para": 3, "path": ["1. 구매 승인", "1.2 승인 한도"], "kind": "heading"}

    assert locator.anchor(shuffled) == locator.anchor(HEADING)


def test_anchor_round_trips_through_parse_anchor():
    for value in (PAGE, HEADING, SHEET_RANGE, SLIDE, LINE):
        assert locator.parse_anchor(locator.anchor(value)) == value


def test_anchor_keeps_korean_text_readable():
    assert "1. 구매 승인" in locator.anchor(HEADING)


def test_different_locators_have_different_anchors():
    assert locator.anchor(LINE) != locator.anchor({"kind": "line", "start": 12, "end": 19})


def test_check_sql_lists_exactly_the_locator_kinds():
    in_list = re.search(r"IN \((.*)\)", locator.LOCATOR_KIND_CHECK_SQL).group(1)
    listed = re.findall(r"'([a-z_]+)'", in_list)

    assert sorted(listed) == sorted(locator.LOCATOR_KINDS)


def _check_passes(kind):
    # ChunkBlock CHECK의 원천 조각을 실제 PostgreSQL에서 평가한다. 컬럼 이름은 loc으로 바꿔 쓴다.
    sql = f"SELECT 1 FROM (SELECT %s::jsonb AS loc) t WHERE {locator.check_sql('loc')}"
    with connection.cursor() as cursor:
        cursor.execute(sql, [f'{{"kind": "{kind}"}}'])
        return cursor.fetchone() is not None


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["page", "heading", "sheet_range", "slide", "line"])
def test_check_sql_accepts_each_kind_in_postgresql(kind):
    assert _check_passes(kind)


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["paragraph", "", "PAGE"])
def test_check_sql_rejects_other_kinds_in_postgresql(kind):
    assert not _check_passes(kind)


@pytest.mark.django_db
def test_check_sql_rejects_a_locator_without_kind_in_postgresql():
    sql = f"SELECT 1 FROM (SELECT %s::jsonb AS loc) t WHERE {locator.check_sql('loc')}"
    with connection.cursor() as cursor:
        cursor.execute(sql, ['{"page": 1}'])
        assert cursor.fetchone() is None


@pytest.mark.parametrize("value", ["A1:F50\n", "A1\n", "\nA1", "A1 ", " A1:B2"])
def test_sheet_range_with_surrounding_whitespace_or_newline_is_rejected(value):
    with pytest.raises(locator.InvalidLocator):
        locator.validate_locator({"kind": "sheet_range", "sheet": "Sheet1", "range": value})
