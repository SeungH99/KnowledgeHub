"""인용 표시 사본(ERD 2.5 `citation_snapshots`, 확장 D43, T7): 형식별 locator를 담고, 만드는 함수와 내보내는 함수가 짝이다."""

import json

import pytest

from conversations import citations
from library.documents.models import ChunkBlock
from library.formats import locator as locators
from tests.factories import make_org
from tests.search_helpers import add_chunk, make_indexed_document

pytestmark = pytest.mark.django_db

# 위치 종류 5개와 그 종류를 쓰는 형식. 1단계가 켜 둔 형식 밖이어도 사본은 같은 모양이다.
KINDS = [
    ("pdf", {"kind": "page", "page": 2, "para": 1}, "2쪽"),
    ("md", {"kind": "heading", "path": ["구매 규정", "발주"], "para": 3}, "구매 규정 > 발주"),
    ("xlsx", {"kind": "sheet_range", "sheet": "Sheet1", "range": "A26:F50"}, "Sheet1 A26:F50"),
    ("pptx", {"kind": "slide", "slide": 4}, "슬라이드 4"),
    ("txt", {"kind": "line", "start": 12, "end": 18}, "12~18줄"),
]


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.mark.parametrize("format_name, locator, label", KINDS)
def test_the_snapshot_keeps_the_locator_of_each_format_and_its_one_line_label(org, format_name, locator, label):
    document, version, job, chunks = make_indexed_document(org, format=format_name, texts=["가상 근거 문단"])
    ChunkBlock.objects.filter(chunk=chunks[0]).update(locator=locator)

    snapshot = citations.build_snapshot(chunks[0], "c1")

    assert snapshot == {
        "id": "c1",
        "kind": "citation",
        "chunk_id": str(chunks[0].id),
        "document_id": str(document.id),
        "document_title": document.title,
        "version_id": str(version.id),
        "version_no": 1,
        "locator": locator,
        "location_label": label,
        "paragraphs": [{"block_index": 0, "text": "가상 근거 문단"}],
    }
    citations.validate_snapshot(snapshot)
    assert json.loads(json.dumps(snapshot)) == snapshot


def test_a_multi_block_chunk_leads_with_its_first_block_locator_and_keeps_every_paragraph(org):
    document, version, job, _ = make_indexed_document(org, format="pdf")
    chunk = add_chunk(document, version, job, "첫", ordinal=5, locator={"kind": "page", "page": 3, "para": 1})
    ChunkBlock.objects.create(org=org, chunk=chunk, block_index=1, text="둘", locator={"kind": "page", "page": 4, "para": 1})

    snapshot = citations.build_snapshot(chunk, "c2", kind="evidence")

    assert snapshot["kind"] == "evidence" and snapshot["id"] == "c2"
    assert snapshot["locator"] == {"kind": "page", "page": 3, "para": 1}
    assert snapshot["location_label"] == "3쪽"
    assert snapshot["paragraphs"] == [{"block_index": 0, "text": "첫"}, {"block_index": 1, "text": "둘"}]


def test_the_public_citation_has_the_result_shape_with_a_file_url(org):
    document, version, job, chunks = make_indexed_document(org, format="pdf", texts=["가상 근거"])
    snapshot = citations.build_snapshot(chunks[0], "c1")

    public = citations.public_citation(snapshot, org.id)

    assert public == {
        "id": "c1",
        "chunk_id": str(chunks[0].id),
        "document": {"id": str(document.id), "title": document.title},
        "version": {"id": str(version.id), "version_no": 1},
        "locator": snapshot["locator"],
        "location_label": snapshot["location_label"],
        "paragraphs": [{"block_index": 0, "text": "가상 근거"}],
        "file_url": f"/api/v1/organizations/{org.id}/documents/{document.id}/versions/{version.id}/file/",
    }


def test_a_snapshot_with_a_malformed_locator_or_missing_key_is_rejected(org):
    _, _, _, chunks = make_indexed_document(org, texts=["가상 근거"])
    good = citations.build_snapshot(chunks[0], "c1")

    with pytest.raises(locators.InvalidLocator):
        citations.validate_snapshot({**good, "locator": {"kind": "page", "page": 0, "para": 1}})
    with pytest.raises(locators.InvalidLocator):
        citations.validate_snapshot({**good, "locator": {"kind": "table"}})
    with pytest.raises(ValueError):
        citations.validate_snapshot({key: value for key, value in good.items() if key != "paragraphs"})
    with pytest.raises(ValueError):
        citations.validate_snapshot({**good, "kind": "quote"})


@pytest.mark.parametrize("kind", ["citation", "evidence"])
@pytest.mark.parametrize(
    "changes",
    [
        {"chunk_id": "abc"},
        {"document_id": "abc"},
        {"version_id": "abc"},
        {"chunk_id": 5},
        {"version_no": "1"},
        {"version_no": True},
        {"version_no": 0},
        {"id": 1},
        {"document_title": None},
        {"location_label": 3},
        {"paragraphs": ["문단"]},
        {"paragraphs": [{"block_index": 0}]},
        {"paragraphs": [{"block_index": "0", "text": "문단"}]},
        {"paragraphs": [{"block_index": 0, "text": "문단", "extra": 1}]},
    ],
    ids=lambda changes: ",".join(changes),
)
def test_every_snapshot_kind_rejects_malformed_identifiers_and_shapes(org, kind, changes):
    _, _, _, chunks = make_indexed_document(org, texts=["가상 근거"])
    good = citations.build_snapshot(chunks[0], "c1", kind=kind)

    with pytest.raises(ValueError):
        citations.validate_snapshot({**good, **changes})
