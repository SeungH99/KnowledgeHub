"""조직 범위 접근 장치: 활성 멤버십, 역할, 정보 없는 404, 철회 즉시 반영(API 명세서 1절, 시스템 아키텍처 3.3)."""

import json
import uuid

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from organizations.models import Membership, Role
from tests.api_client import body, csrf_token, logged_in_client, new_client, post
from tests.factories import make_membership, make_org, make_user

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.scoped_urls")]


def url(org, name="ping"):
    org_id = org.id if hasattr(org, "id") else org
    return f"/api/v1/organizations/{org_id}/{name}/"


def comparable(response):
    """응답에서 요청마다 다른 값(request_id)만 빼고 본문 전체를 비교한다."""
    data = body(response)
    data.pop("request_id")
    return response.status_code, response["Content-Type"], data


def test_anonymous_request_is_401_auth_required():
    response = new_client().get(url(make_org()))

    assert response.status_code == 401
    assert body(response)["code"] == "AUTH_REQUIRED"


def test_active_member_reads_with_the_organization_and_role_available_to_the_view():
    org = make_org()
    make_membership(org, make_user("hana"), Role.MEMBER)

    response = logged_in_client("hana").get(url(org))

    assert response.status_code == 200
    assert body(response) == {"org_id": str(org.id), "role": "MEMBER"}


def test_another_organization_is_the_same_404_as_a_missing_one():
    mine, other = make_org(), make_org()
    make_membership(mine, make_user("hana"))
    client = logged_in_client("hana")

    foreign = client.get(url(other))
    missing = client.get(url(uuid.uuid4()))

    assert foreign.status_code == 404
    assert body(foreign)["code"] == "NOT_FOUND"
    assert comparable(foreign) == comparable(missing)


@pytest.mark.parametrize("raw", ["not-a-uuid", "{}", "0" * 32, "URN:UUID:" + "0" * 36])
def test_org_id_that_is_not_a_hyphenated_uuid_is_404(raw):
    make_membership(make_org(), make_user("hana"))

    assert logged_in_client("hana").get(url(raw)).status_code == 404


def test_hyphenless_uuid_of_an_own_organization_is_404():
    org = make_org()
    make_membership(org, make_user("hana"))

    assert logged_in_client("hana").get(url(org.id.hex)).status_code == 404


def test_revoked_membership_is_a_404_on_the_very_next_request():
    org, user = make_org(), make_user("hana")
    make_membership(org, user)
    client = logged_in_client("hana")
    assert client.get(url(org)).status_code == 200
    before_missing = client.get(url(uuid.uuid4()))

    Membership.objects.filter(org=org, user=user).update(revoked_at=timezone.now())

    revoked = client.get(url(org))
    assert revoked.status_code == 404
    assert comparable(revoked) == comparable(before_missing)


def test_restoring_a_revoked_membership_gives_access_again():
    org, user = make_org(), make_user("hana")
    make_membership(org, user, revoked=True)
    client = logged_in_client("hana")
    assert client.get(url(org)).status_code == 404

    Membership.objects.filter(org=org, user=user).update(revoked_at=None)

    assert client.get(url(org)).status_code == 200


@pytest.mark.parametrize("role", [Role.MEMBER, Role.DEMO])
def test_insufficient_role_in_the_same_organization_is_403_role_required(role):
    org = make_org()
    make_membership(org, make_user("hana"), role)

    response = logged_in_client("hana").get(url(org, "admin-ping"))

    assert response.status_code == 403
    assert body(response)["code"] == "ROLE_REQUIRED"


def test_admin_passes_an_admin_only_view():
    org = make_org()
    make_membership(org, make_user("boss"), Role.ADMIN)

    assert logged_in_client("boss").get(url(org, "admin-ping")).status_code == 200


def test_role_of_another_organization_does_not_count():
    mine, other = make_org(), make_org()
    user = make_user("hana")
    make_membership(mine, user, Role.ADMIN)
    make_membership(other, user, Role.MEMBER)

    response = logged_in_client("hana").get(url(other, "admin-ping"))

    assert response.status_code == 403


def test_method_roles_apply_per_method():
    org = make_org()
    make_membership(org, make_user("hana"), Role.MEMBER)
    make_membership(org, make_user("boss"), Role.ADMIN)
    member, admin = logged_in_client("hana"), logged_in_client("boss")

    assert member.get(url(org, "mixed")).status_code == 200
    assert post(member, url(org, "mixed"), {}, csrf_token(member)).status_code == 403
    assert post(admin, url(org, "mixed"), {}, csrf_token(admin)).status_code == 200


def test_write_without_a_csrf_token_is_csrf_failed_before_any_role_check():
    org = make_org()
    make_membership(org, make_user("boss"), Role.ADMIN)

    response = post(logged_in_client("boss"), url(org, "mixed"), {})

    assert response.status_code == 403
    assert json.loads(response.content)["code"] == "CSRF_FAILED"


def test_a_view_that_declares_no_roles_is_a_configuration_error_not_an_open_door():
    org = make_org()
    make_membership(org, make_user("hana"))
    client = logged_in_client("hana")
    client.raise_request_exception = True

    with pytest.raises(ImproperlyConfigured):
        client.get(url(org, "undeclared"))
