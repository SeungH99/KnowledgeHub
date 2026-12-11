"""GET chunks/{id}/ (API 명세서 5절, 시스템 아키텍처 4.4): 요청마다 열람 ACL과 활성 색인 소속을 판정하고, 거절은 모두 같은 404다."""

import uuid

import pytest
from django.utils import timezone

from library.documents.models import Chunk, ChunkBlock, Document
from library.formats import locator as locators
from organizations.models import DepartmentMembership, Membership, Role
from tests.api_client import body, new_client
from tests.document_api import api_url
from tests.factories import make_department, make_org
from tests.search_helpers import add_chunk
from tests.viewer_helpers import make_stored_document, neutral, reader_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


def chunk_url(org, chunk_id):
    return api_url(org, f"chunks/{chunk_id}/")


def test_a_reader_gets_the_chunk_with_document_version_locator_blocks_and_file_url(org):
    document, version, _, chunks = make_stored_document(org, format="md", texts=["첫 문단", "둘째 문단"])
    client, _ = reader_client(org, "reader")

    response = client.get(chunk_url(org, chunks[1].id))

    assert response.status_code == 200
    data = body(response)
    assert data["chunk_id"] == str(chunks[1].id)
    assert data["document"] == {"id": str(document.id), "title": document.title, "format": "md"}
    assert data["version"] == {"id": str(version.id), "version_no": 1}
    assert data["locator"] == {"kind": "heading", "path": ["가상 규정"], "para": 2}
    assert data["location_label"] == "가상 규정"
    assert data["blocks"] == [{"block_index": 0, "text": "둘째 문단", "locator": {"kind": "heading", "path": ["가상 규정"], "para": 2}}]
    assert data["file_url"] == f"/api/v1/organizations/{org.id}/documents/{document.id}/versions/{version.id}/file/"
    assert response["Cache-Control"] == "no-store, private"


@pytest.mark.parametrize("role", [Role.ADMIN, Role.MEMBER, Role.DEMO])
def test_every_role_reads_a_chunk_under_the_same_acl(org, role):
    _, _, _, chunks = make_stored_document(org)
    client, _ = reader_client(org, f"reader-{role}", role)

    assert client.get(chunk_url(org, chunks[0].id)).status_code == 200


def test_the_first_block_locator_leads_and_blocks_keep_their_order(org):
    document, version, job, _ = make_stored_document(org)
    chunk = add_chunk(document, version, job, "둘", ordinal=5, locator={"kind": "page", "page": 3, "para": 1})
    ChunkBlock.objects.create(org=org, chunk=chunk, block_index=1, text="셋", locator={"kind": "page", "page": 4, "para": 1})
    client, _ = reader_client(org, "reader")

    data = body(client.get(chunk_url(org, chunk.id)))

    assert data["locator"] == {"kind": "page", "page": 3, "para": 1}
    assert data["location_label"] == "3쪽"
    assert [block["block_index"] for block in data["blocks"]] == [0, 1]


def denied_cases(org):
    """같은 요청자가 같은 404를 받아야 하는 경우들. (이름, 청크 ID)."""
    purchasing = make_department(org, "구매팀")
    _, _, _, department_chunks = make_stored_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    deleted, _, _, deleted_chunks = make_stored_document(org)
    Document.objects.filter(pk=deleted.pk).update(deleted_at=timezone.now())
    _, _, _, other_chunks = make_stored_document(make_org("다른 조직"))
    draft_doc, version, job, _ = make_stored_document(org)
    orphan = add_chunk(draft_doc, version, _stale_job(draft_doc, version), "활성이 아닌 색인의 청크")
    return {
        "부서 밖": department_chunks[0].id,
        "지운 문서": deleted_chunks[0].id,
        "다른 조직": other_chunks[0].id,
        "활성 색인 밖": orphan.id,
        "없는 ID": uuid.uuid4(),
        "형식 오류 ID": "not-a-uuid",
    }


def _stale_job(document, version):
    from tests.document_helpers import make_job

    return make_job(version, status="READY", kind="REINDEX")


def test_every_denial_is_the_same_404_with_no_store_private(org):
    client, _ = reader_client(org, "reader")

    responses = {name: client.get(chunk_url(org, chunk_id)) for name, chunk_id in denied_cases(org).items()}

    assert {name: response.status_code for name, response in responses.items()} == {name: 404 for name in responses}
    assert len({neutral(response) for response in responses.values()}) == 1
    assert next(iter(responses.values()))["Cache-Control"] == "no-store, private"
    assert body(next(iter(responses.values())))["code"] == "NOT_FOUND"


def test_a_non_member_of_the_organization_gets_the_same_404(org):
    _, _, _, chunks = make_stored_document(org)
    other = make_org("다른 조직")
    client, _ = reader_client(other, "outsider")

    assert neutral(client.get(chunk_url(org, chunks[0].id)))[0] == 404


def test_an_unauthenticated_request_is_401(org):
    _, _, _, chunks = make_stored_document(org)

    assert new_client().get(chunk_url(org, chunks[0].id)).status_code == 401


def test_revocation_takes_effect_on_the_very_next_request_and_a_repeat_is_refused(org):
    _, _, _, chunks = make_stored_document(org)
    client, user = reader_client(org, "reader")
    assert client.get(chunk_url(org, chunks[0].id)).status_code == 200

    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    assert client.get(chunk_url(org, chunks[0].id)).status_code == 404
    assert client.get(chunk_url(org, chunks[0].id), HTTP_IF_NONE_MATCH='"anything"').status_code == 404


def test_leaving_the_department_takes_effect_on_the_next_request(org):
    purchasing = make_department(org, "구매팀")
    _, _, _, chunks = make_stored_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    client, user = reader_client(org, "reader", departments=[purchasing])
    assert client.get(chunk_url(org, chunks[0].id)).status_code == 200

    DepartmentMembership.objects.filter(org=org, user=user).delete()

    assert client.get(chunk_url(org, chunks[0].id)).status_code == 404


def test_a_reindex_makes_the_old_chunk_id_a_404_and_the_new_one_readable(org):
    document, version, old_job, old_chunks = make_stored_document(org)
    new_job = _stale_job(document, version)
    Document.objects.filter(pk=document.pk).update(active_index_job_id=new_job.id, target_index_job_id=new_job.id)
    new_chunk = add_chunk(document, version, new_job, "재색인 뒤 본문")
    client, _ = reader_client(org, "reader")

    assert client.get(chunk_url(org, old_chunks[0].id)).status_code == 404
    assert client.get(chunk_url(org, new_chunk.id)).status_code == 200


@pytest.mark.parametrize(
    "value, label",
    [
        ({"kind": "page", "page": 3, "para": 1}, "3쪽"),
        ({"kind": "heading", "path": ["1. 구매 승인", "1.2 승인 한도"], "para": 3}, "1. 구매 승인 > 1.2 승인 한도"),
        ({"kind": "sheet_range", "sheet": "Sheet1", "range": "A26:F50"}, "Sheet1 A26:F50"),
        ({"kind": "slide", "slide": 4}, "슬라이드 4"),
        ({"kind": "line", "start": 12, "end": 18}, "12~18줄"),
        ({"kind": "line", "start": 7, "end": 7}, "7줄"),
    ],
)
def test_the_location_label_reads_naturally_for_each_locator_kind(value, label):
    assert locators.label(value) == label


def test_a_chunk_without_blocks_is_the_same_404_not_a_500(org):
    document, version, job, _ = make_stored_document(org)
    bare = Chunk.objects.create(org=org, document=document, version=version, index_job=job, ordinal=9, text="블록 없는 청크")
    client, _ = reader_client(org, "reader")

    response = client.get(chunk_url(org, bare.id))

    assert response.status_code == 404
    assert body(response)["code"] == "NOT_FOUND"
