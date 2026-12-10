"""GET formats/(API 명세서 3절 `formats/` 행). 이 배포에 켜진 형식만, 역할과 상관없이 준다."""

import re

import pytest

from library.formats import locator, registry
from organizations.models import Role
from tests.api_client import body, logged_in_client, new_client
from tests.factories import make_membership, make_org, make_user

pytestmark = pytest.mark.django_db

EIGHT = ["pdf", "docx", "pptx", "xlsx", "csv", "md", "html", "txt"]
ITEM_KEYS = {"format", "label", "extensions", "magic_summary", "locator_kind", "viewer", "edit_grade", "max_bytes", "icon_key"}


@pytest.fixture
def org():
    return make_org("가상조직")


def url(org):
    return f"/api/v1/organizations/{org.id}/formats/"


def client_with_role(org, role, username):
    make_membership(org, make_user(username), role=role)
    return logged_in_client(username)


def test_stage_one_returns_pdf_md_txt_in_the_list_envelope(org):
    client = client_with_role(org, Role.ADMIN, "boss")

    response = client.get(url(org))

    assert response.status_code == 200
    data = body(response)
    assert [item["format"] for item in data["results"]] == ["pdf", "md", "txt"]
    assert data["count"] == 3
    assert data["next"] is None and data["previous"] is None


def test_pdf_item_matches_the_api_spec_example(org):
    client = client_with_role(org, Role.ADMIN, "boss")

    pdf = body(client.get(url(org)))["results"][0]

    assert pdf == {
        "format": "pdf",
        "label": "PDF",
        "extensions": [".pdf"],
        "magic_summary": "%PDF-",
        "locator_kind": "page",
        "viewer": "pdfjs",
        "edit_grade": "UPLOAD_ONLY",
        "max_bytes": 26214400,
        "icon_key": "file-text",
    }


def test_every_item_has_exactly_the_documented_fields(org):
    client = client_with_role(org, Role.ADMIN, "boss")

    for item in body(client.get(url(org)))["results"]:
        assert set(item) == ITEM_KEYS


@pytest.mark.parametrize("role", [Role.ADMIN, Role.MEMBER, Role.DEMO])
def test_every_role_can_read_the_format_table(org, role):
    client = client_with_role(org, role, f"user-{role}")

    assert client.get(url(org)).status_code == 200


def test_anonymous_gets_401(org):
    assert new_client().get(url(org)).status_code == 401


def test_a_user_of_another_organization_gets_404(org):
    other = make_org("다른가상조직")
    client = client_with_role(other, Role.ADMIN, "outsider")

    assert client.get(url(org)).status_code == 404


def test_only_get_is_allowed(org):
    client = client_with_role(org, Role.ADMIN, "boss")

    assert client.post(url(org), data={}, content_type="application/json").status_code in (403, 405)


def test_response_is_not_cached(org):
    client = client_with_role(org, Role.ADMIN, "boss")

    assert client.get(url(org))["Cache-Control"] == "no-store"


def test_wider_deployment_setting_exposes_more_formats(org, settings):
    settings.ENABLED_FORMATS = EIGHT
    client = client_with_role(org, Role.MEMBER, "reader")

    results = body(client.get(url(org)))["results"]

    assert [item["format"] for item in results] == list(registry.ALL_FORMATS)


def test_max_bytes_follows_the_upload_limits_setting(org, settings):
    settings.UPLOAD_MAX_BYTES = {**settings.UPLOAD_MAX_BYTES, "pdf": 1234}
    client = client_with_role(org, Role.MEMBER, "reader")

    assert body(client.get(url(org)))["results"][0]["max_bytes"] == 1234


def test_formats_response_set_equals_locator_set_equals_check_set(org, settings):
    """완료 조건: /formats 응답의 위치 종류 집합 = locator 모듈의 집합 = ChunkBlock CHECK 집합.

    CHECK 모델은 다음 이슈에 생기므로 locator 모듈이 CHECK에 쓸 SQL 조각을 내보내고 시험이 그 조각을 읽어 대조한다.
    """
    settings.ENABLED_FORMATS = EIGHT
    client = client_with_role(org, Role.MEMBER, "reader")

    response_kinds = {item["locator_kind"] for item in body(client.get(url(org)))["results"]}
    check_in_list = re.search(r"IN \((.*)\)", locator.check_sql("locator")).group(1)
    check_kinds = set(re.findall(r"'([a-z_]+)'", check_in_list))

    assert response_kinds == set(locator.LOCATOR_KINDS) == check_kinds


def test_default_deployment_exposes_only_kinds_inside_the_locator_set(org):
    client = client_with_role(org, Role.MEMBER, "reader")

    kinds = {item["locator_kind"] for item in body(client.get(url(org)))["results"]}

    assert kinds == {"page", "heading", "line"}
    assert kinds < set(locator.LOCATOR_KINDS)
