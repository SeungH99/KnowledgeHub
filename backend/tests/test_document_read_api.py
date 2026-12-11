"""GET documents/ 와 GET documents/{id}/ (API 명세서 3절, 확장 D63). 관리 범위 안의 문서만, 저장 전·파일 대기는 만든 사람과 ORG_ALL만 이름을 노출한다.

MEMBER·DEMO의 읽기 전용 목록과 ADMIN 목록의 열람 가능 READY 합집합은 tests/test_member_lists.py다(이슈 7). 문서 상세는 ADMIN만이다.
"""

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from library.documents.models import Document
from organizations.models import Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url
from tests.document_helpers import make_document, make_job, make_ready_document, make_version
from tests.factories import make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def boss(org):
    client, membership = admin_client(org, "boss")
    return client, membership.user


def list_documents(client, org, query=""):
    return client.get(api_url(org, f"documents/{query}"))


def detail(client, org, document_id):
    return client.get(api_url(org, f"documents/{document_id}/"))


def ids_of(response):
    return [item["id"] for item in body(response)["results"]]


def test_the_list_is_sorted_by_updated_at_then_id_descending_and_uses_the_page_contract(org, boss):
    client, user = boss
    now = timezone.now()
    old = make_document(org, user=user, title="오래됨.pdf")
    new = make_document(org, user=user, title="최근.pdf")
    tie_a, tie_b = make_document(org, user=user, title="같음1.pdf"), make_document(org, user=user, title="같음2.pdf")
    for document, delta in ((old, 30), (new, 1), (tie_a, 10), (tie_b, 10)):
        Document.objects.filter(pk=document.pk).update(updated_at=now - timedelta(minutes=delta))
    tied = sorted([tie_a.id, tie_b.id], key=str, reverse=True)

    response = list_documents(client, org)

    assert response.status_code == 200
    data = body(response)
    assert (data["count"], data["next"], data["previous"]) == (4, None, None)
    assert ids_of(response) == [str(new.id), *map(str, tied), str(old.id)]
    assert response["Cache-Control"] == "no-store"
    second = body(list_documents(client, org, "?page_size=2&page=2"))
    assert (second["count"], second["previous"], second["next"]) == (4, 1, None)
    assert [item["id"] for item in second["results"]] == [str(tied[1]), str(old.id)]


def test_a_list_item_has_the_same_shape_as_the_detail(org, boss):
    client, user = boss
    document, _, _ = make_ready_document(org, user=user)

    item = body(list_documents(client, org))["results"][0]

    # 목록 항목은 상세에 can_manage(관리 범위 안이면 true)를 더한 모양이다(이슈 7 리뷰 반영).
    assert item.pop("can_manage") is True
    assert item == body(detail(client, org, document.id))


def test_filters_by_folder_format_and_job_status(org, boss):
    client, user = boss
    folder_a, folder_b = make_folder(org, name="가 폴더"), make_folder(org, name="나 폴더")
    pdf, _, _ = make_ready_document(org, folder_a, user, title="가.pdf", format="pdf")
    md_document = make_document(org, folder_b, user, title="나.md", format="md")
    version = make_version(md_document)
    failed = make_job(version, status="FAILED")
    Document.objects.filter(pk=md_document.pk).update(target_index_job_id=failed.id)

    assert ids_of(list_documents(client, org, f"?folder_id={folder_a.id}")) == [str(pdf.id)]
    assert ids_of(list_documents(client, org, "?format=md")) == [str(md_document.id)]
    assert ids_of(list_documents(client, org, "?job_status=FAILED")) == [str(md_document.id)]
    assert ids_of(list_documents(client, org, "?job_status=READY")) == [str(pdf.id)]
    assert ids_of(list_documents(client, org, f"?folder_id={folder_a.id}&format=md")) == []


def test_an_unknown_hidden_or_foreign_folder_filter_is_an_empty_list_and_a_malformed_one_is_400(org, boss):
    client, user = boss
    make_document(org, user=user)
    foreign = make_folder(make_org("남의 조직"))

    for folder_id in (uuid.uuid4(), foreign.id):
        response = list_documents(client, org, f"?folder_id={folder_id}")
        assert response.status_code == 200
        assert (body(response)["count"], body(response)["results"]) == (0, [])
    for query in ("?folder_id=nope", "?format=hwp", "?job_status=DONE", "?page=0"):
        bad = list_documents(client, org, query)
        assert (bad.status_code, body(bad)["code"]) == (400, "INVALID_INPUT")


def test_the_scope_rules_apply_to_the_list(org):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    boss_client, _ = admin_client(org, "boss")
    owner_client, owner = admin_client(org, "owner", purchasing)
    colleague_client, _ = admin_client(org, "colleague", purchasing)
    sales_client, _ = admin_client(org, "sales", sales)
    kwargs = {"visibility": "DEPARTMENTS", "departments": [purchasing]}
    ready = make_document(org, user=owner.user, title="공개.pdf", **kwargs)
    draft = make_document(org, user=owner.user, title="저장 전.md", format="md", lifecycle="DRAFT", **kwargs)
    waiting = make_document(org, user=owner.user, title="대기.md", format="md", lifecycle="UPLOAD_PENDING", **kwargs)
    everyone = make_document(org, user=owner.user, title="전체.pdf")
    deleted = make_document(org, user=owner.user, title="지움.pdf", deleted_at=timezone.now(), **kwargs)
    make_document(make_org("남의 조직"), title="남의 문서.pdf")

    assert set(ids_of(list_documents(boss_client, org))) == {str(d.id) for d in (ready, draft, waiting, everyone)}
    assert set(ids_of(list_documents(owner_client, org))) == {str(d.id) for d in (ready, draft, waiting)}
    assert ids_of(list_documents(colleague_client, org)) == [str(ready.id)]  # 남의 저장 전·파일 대기 이름은 안 보인다
    assert ids_of(list_documents(sales_client, org)) == []
    assert str(deleted.id) not in ids_of(list_documents(boss_client, org))


def test_the_other_organizations_documents_are_never_counted(org, boss):
    client, user = boss
    make_document(make_org("남의 조직"), title="남의 문서.pdf")

    assert body(list_documents(client, org))["count"] == 0


def test_members_get_403_on_the_detail_and_scopeless_admins_see_an_empty_list(org):
    member = make_user("member")
    make_membership(org, member, Role.MEMBER)
    scopeless = make_user("scopeless")
    make_membership(org, scopeless, Role.ADMIN)
    make_document(org)

    assert detail(logged_in_client("member"), org, uuid.uuid4()).status_code == 403
    response = list_documents(logged_in_client("scopeless"), org)
    assert (response.status_code, body(response)["count"]) == (200, 0)


def test_the_detail_shape_for_a_document_with_an_active_version_and_a_failed_target_job(org, boss):
    client, user = boss
    department = make_department(org, "구매팀")
    folder = make_folder(org, name="구매 규정")
    document, version, job = make_ready_document(
        org, folder, user, title="가상 구매 승인 절차.pdf", visibility="DEPARTMENTS", departments=[department]
    )
    second = make_version(document, version_no=2)
    failed = make_job(second, kind="REPLACE", status="FAILED", failure_code="PDF_PAGE_LIMIT")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=failed.id)

    data = body(detail(client, org, document.id))

    assert set(data) == {
        "id", "title", "format", "lifecycle", "pending_expires_at", "folder", "visibility", "editing_by",
        "active_version", "target_job", "updated_at",
    }
    assert data["title"] == "가상 구매 승인 절차.pdf" and data["format"] == "pdf" and data["lifecycle"] == "READY"
    assert data["folder"] == {"id": str(folder.id), "name": "구매 규정"}
    assert data["visibility"] == {"type": "DEPARTMENTS", "departments": [{"id": str(department.id), "name": "구매팀"}]}
    assert data["editing_by"] is None and data["pending_expires_at"] is None
    assert data["active_version"] == {
        "id": str(version.id), "version_no": 1, "activated_at": data["active_version"]["activated_at"],
    }
    assert data["active_version"]["activated_at"].endswith("Z")
    assert data["target_job"]["id"] == str(failed.id)
    assert (data["target_job"]["kind"], data["target_job"]["status"], data["target_job"]["version_no"]) == ("REPLACE", "FAILED", 2)
    assert data["target_job"]["failure"] == {
        "code": "PDF_PAGE_LIMIT", "message": "페이지 수가 설정된 한도를 넘었습니다.", "next_action": "REPLACE_FILE",
    }
    assert data["updated_at"].endswith("Z")


def test_a_pending_document_shows_when_the_wait_expires(org, boss):
    client, user = boss
    document = make_document(org, user=user, title="대기.md", format="md", lifecycle="UPLOAD_PENDING")

    data = body(detail(client, org, document.id))

    assert data["lifecycle"] == "UPLOAD_PENDING"
    assert data["active_version"] is None and data["target_job"] is None
    expected = (Document.objects.get(pk=document.pk).created_at + timedelta(hours=24)).isoformat().replace("+00:00", "Z")
    assert data["pending_expires_at"] == expected


def test_a_first_time_failure_has_no_active_version(org, boss):
    client, user = boss
    document = make_document(org, user=user)
    failed = make_job(make_version(document), status="FAILED", failure_code="PDF_NO_TEXT")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=failed.id)

    data = body(detail(client, org, document.id))

    assert data["active_version"] is None
    assert data["target_job"]["status"] == "FAILED"


def test_detail_is_404_for_missing_deleted_foreign_out_of_scope_and_hidden_pending_documents(org):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    owner_client, owner = admin_client(org, "owner", purchasing)
    colleague_client, _ = admin_client(org, "colleague", purchasing)
    sales_client, _ = admin_client(org, "sales", sales)
    kwargs = {"visibility": "DEPARTMENTS", "departments": [purchasing]}
    hidden_pending = make_document(org, user=owner.user, lifecycle="UPLOAD_PENDING", format="md", title="a.md", **kwargs)
    ready = make_document(org, user=owner.user, **kwargs)
    deleted = make_document(org, user=owner.user, deleted_at=timezone.now(), **kwargs)
    foreign_org = make_org("남의 조직")
    foreign = make_document(foreign_org)

    assert detail(owner_client, org, ready.id).status_code == 200
    assert detail(owner_client, org, hidden_pending.id).status_code == 200
    responses = [
        detail(colleague_client, org, hidden_pending.id),
        detail(sales_client, org, ready.id),
        detail(owner_client, org, deleted.id),
        detail(owner_client, org, foreign.id),
        detail(owner_client, org, uuid.uuid4()),
        detail(owner_client, org, "not-a-uuid"),
    ]
    assert [response.status_code for response in responses] == [404] * 6
    bodies = {response.content.replace(response["X-Request-ID"].encode(), b"") for response in responses}
    assert len(bodies) == 1


def test_the_pending_wait_follows_the_one_cleanup_setting(org, boss, settings):
    settings.CLEANUP_UPLOAD_PENDING_HOURS = 48
    client, user = boss
    document = make_document(org, user=user, title="대기.md", format="md", lifecycle="UPLOAD_PENDING")

    data = body(detail(client, org, document.id))

    expected = (Document.objects.get(pk=document.pk).created_at + timedelta(hours=48)).isoformat().replace("+00:00", "Z")
    assert data["pending_expires_at"] == expected


def test_the_upload_stage_expires_after_the_cleanup_setting_not_a_second_copy_of_24_hours(settings):
    from types import SimpleNamespace

    from django.utils import timezone

    from library.upload_batch.serializers import _stage

    settings.CLEANUP_UPLOAD_PENDING_HOURS = 48
    document = SimpleNamespace(lifecycle="UPLOAD_PENDING", created_at=timezone.now() - timedelta(hours=30))

    assert _stage(document, None, timezone.now()) == "UPLOAD_PENDING"  # 30시간은 24시간 복사본이면 "업로드 안 됨"이다
    settings.CLEANUP_UPLOAD_PENDING_HOURS = 24
    assert _stage(document, None, timezone.now()) == "UPLOAD_EXPIRED"
