"""접근 판정 확인 API (API 명세서 6절, KH-F09). ADMIN만, DEMO 막음. 판정은 쌍별 설명 함수 explain_access다."""

import re

import pytest
from django.utils import timezone

from library.documents.models import Document
from organizations.models import DepartmentMembership, Membership, Role
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url
from tests.document_helpers import make_document
from tests.factories import make_admin, make_department, make_membership, make_org, make_user
from tests.search_helpers import make_indexed_document, make_state_document
from tests.viewer_helpers import neutral, reader_client

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


def check(client, org, user_id, document_id):
    return client.get(api_url(org, f"access-check/?user_id={user_id}&document_id={document_id}"))


def test_the_check_reports_each_reason_and_the_overall_decision(org):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    document, _, _, _ = make_indexed_document(org, title="가상 구매 승인 절차.pdf", visibility="DEPARTMENTS", departments=[purchasing])
    boss, _ = admin_client(org, "boss")
    sales_member = make_user("sales")
    make_membership(org, sales_member, Role.MEMBER)
    DepartmentMembership.objects.create(org=org, department=sales, user=sales_member)

    response = check(boss, org, sales_member.id, document.id)

    assert response.status_code == 200
    data = body(response)
    assert data["user"] == {"id": str(sales_member.id), "display_name": "sales"}
    assert data["document"] == {"id": str(document.id), "title": "가상 구매 승인 절차.pdf"}
    assert data["allowed"] is False
    assert data["reasons"] == [
        {"code": "MEMBERSHIP", "passed": True},
        {"code": "DEPARTMENT", "passed": False},
        {"code": "DELETED", "passed": True},
        {"code": "ACTIVE_VERSION", "passed": True},
    ]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", data["decided_at"])


def test_an_allowed_pair_passes_every_reason(org):
    document, _, _, _ = make_indexed_document(org)
    boss, _ = admin_client(org, "boss")
    member = make_user("member")
    make_membership(org, member, Role.MEMBER)

    data = body(check(boss, org, member.id, document.id))

    assert data["allowed"] is True
    assert all(reason["passed"] for reason in data["reasons"])


@pytest.mark.parametrize("state", ["DRAFT", "UPLOAD_PENDING", "READY_NO_ACTIVE"])
def test_unindexed_states_fail_the_active_version_reason(org, state):
    document, _ = make_state_document(org, state)
    boss, _ = admin_client(org, "boss")
    member = make_user("member")
    make_membership(org, member, Role.MEMBER)

    data = body(check(boss, org, member.id, document.id))

    assert data["allowed"] is False
    assert {reason["code"]: reason["passed"] for reason in data["reasons"]} == {
        "MEMBERSHIP": True, "DEPARTMENT": True, "DELETED": True, "ACTIVE_VERSION": False,
    }


def test_a_member_of_the_organization_without_department_fails_the_department_reason_even_for_an_org_all_admin_target(org):
    purchasing = make_department(org, "구매팀")
    document, _, _, _ = make_indexed_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    boss, boss_membership = admin_client(org, "boss")

    data = body(check(boss, org, boss_membership.user_id, document.id))

    assert data["allowed"] is False
    assert {reason["code"]: reason["passed"] for reason in data["reasons"]}["DEPARTMENT"] is False


def test_the_target_must_be_an_active_member_and_the_document_inside_the_admins_scope_else_the_same_404(org):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    membership = make_admin(org, purchasing, username="dept-admin")
    client = logged_in_client("dept-admin")
    inside, _, _, _ = make_indexed_document(org, visibility="DEPARTMENTS", departments=[purchasing])
    outside, _, _, _ = make_indexed_document(org, visibility="DEPARTMENTS", departments=[sales])
    org_wide, _, _, _ = make_indexed_document(org)
    foreign_doc, _, _, _ = make_indexed_document(make_org("다른 조직"))
    revoked = make_user("revoked")
    make_membership(org, revoked, Role.MEMBER, revoked=True)
    foreigner = make_user("foreigner")
    make_membership(make_org("남의 조직"), foreigner, Role.MEMBER)
    stranger = make_user("stranger")
    target = make_user("target")
    make_membership(org, target, Role.MEMBER)
    draft_of_others, _ = make_state_document(org, "DRAFT", visibility="DEPARTMENTS", departments=[purchasing])

    responses = [
        check(client, org, target.id, outside.id),
        check(client, org, target.id, org_wide.id),
        check(client, org, target.id, foreign_doc.id),
        check(client, org, target.id, draft_of_others.id),
        check(client, org, target.id, "00000000-0000-4000-8000-000000000000"),
        check(client, org, revoked.id, inside.id),
        check(client, org, foreigner.id, inside.id),
        check(client, org, stranger.id, inside.id),
        check(client, org, 999999999, inside.id),
    ]

    assert {response.status_code for response in responses} == {404}
    assert len({neutral(response) for response in responses}) == 1
    assert check(client, org, target.id, inside.id).status_code == 200
    assert membership.user_id != target.id


@pytest.mark.parametrize("query", ["", "?user_id=1", "?document_id=00000000-0000-4000-8000-000000000000", "?user_id=abc&document_id=00000000-0000-4000-8000-000000000000", "?user_id=1&document_id=oops"])
def test_missing_or_malformed_ids_are_400(org, query):
    boss, _ = admin_client(org, "boss")

    response = boss.get(api_url(org, f"access-check/{query}"))

    assert (response.status_code, body(response)["code"]) == (400, "INVALID_INPUT")


@pytest.mark.parametrize("role", [Role.MEMBER, Role.DEMO])
def test_members_and_demo_are_blocked_from_every_access_check_path(org, role):
    document, _, _, _ = make_indexed_document(org)
    client, user = reader_client(org, f"reader-{role}", role)

    responses = [
        client.get(api_url(org, "access-check/users/")),
        client.get(api_url(org, "access-check/documents/")),
        check(client, org, user.id, document.id),
    ]

    assert [response.status_code for response in responses] == [403, 403, 403]
    assert {body(response)["code"] for response in responses} == {"ROLE_REQUIRED"}


def test_the_user_list_has_only_current_active_members_with_filter_and_paging(org):
    boss, _ = admin_client(org, "boss")
    for name in ("alpha", "beta"):
        make_membership(org, make_user(name), Role.MEMBER)
    make_membership(org, make_user("gone"), Role.MEMBER, revoked=True)
    make_membership(make_org("남의 조직"), make_user("elsewhere"), Role.MEMBER)
    make_user("nobody")

    everyone = body(boss.get(api_url(org, "access-check/users/")))
    filtered = body(boss.get(api_url(org, "access-check/users/?q=alp")))
    paged = body(boss.get(api_url(org, "access-check/users/?page_size=2")))

    assert [item["display_name"] for item in everyone["results"]] == ["alpha", "beta", "boss"]
    assert set(everyone["results"][0]) == {"id", "display_name", "role"}
    assert everyone["results"][0]["role"] == "MEMBER" and everyone["results"][2]["role"] == "ADMIN"
    assert [item["display_name"] for item in filtered["results"]] == ["alpha"]
    assert (paged["count"], len(paged["results"]), paged["next"]) == (3, 2, 2)


def test_the_document_list_has_only_documents_the_admin_may_see_by_name(org):
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    membership = make_admin(org, purchasing, username="dept-admin")
    client = logged_in_client("dept-admin")
    make_indexed_document(org, title="구매 규정.pdf", visibility="DEPARTMENTS", departments=[purchasing])
    make_indexed_document(org, title="영업 규정.pdf", visibility="DEPARTMENTS", departments=[sales])
    make_indexed_document(org, title="전사 공개.pdf")
    deleted, _ = make_state_document(org, "DELETED", visibility="DEPARTMENTS", departments=[purchasing], title="지운 문서.pdf")
    make_document(org, lifecycle="DRAFT", user=membership.user, title="내 저장 전.md", format="md", visibility="DEPARTMENTS", departments=[purchasing])
    make_document(org, lifecycle="DRAFT", title="남의 저장 전.md", format="md", visibility="DEPARTMENTS", departments=[purchasing])

    response = client.get(api_url(org, "access-check/documents/"))
    filtered = client.get(api_url(org, "access-check/documents/?q=구매"))

    assert sorted(item["title"] for item in body(response)["results"]) == ["구매 규정.pdf", "내 저장 전.md"]
    assert set(body(response)["results"][0]) == {"id", "title"}
    assert [item["title"] for item in body(filtered)["results"]] == ["구매 규정.pdf"]


def test_the_check_reflects_a_revocation_on_the_next_call_and_is_not_recorded(org):
    document, _, _, _ = make_indexed_document(org)
    boss, _ = admin_client(org, "boss")
    member = make_user("member")
    make_membership(org, member, Role.MEMBER)
    before = Document.objects.count()
    assert body(check(boss, org, member.id, document.id))["allowed"] is True

    Membership.objects.filter(org=org, user=member).update(revoked_at=timezone.now())

    assert check(boss, org, member.id, document.id).status_code == 404
    assert Document.objects.count() == before
