"""POST upload-batches/ HTTP 계약(API 명세서 3절, 1절 쓰기 키, 8절 멱등, 9절 오류)."""

import uuid

import pytest

from idempotency.models import IdempotencyRecord
from library.documents.models import Document
from library.folders.models import Folder
from library.upload_batch.models import UploadBatch
from organizations.models import Role
from tests.api_client import body, csrf_token, logged_in_client, new_client
from tests.document_api import admin_client, api_url, send
from tests.factories import make_department, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db

MIB = 1024 * 1024


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


@pytest.fixture
def boss(org):
    client, _ = admin_client(org, "boss")
    return client


def payload(root, items, scope=None):
    return {
        "target_folder_id": str(root.id),
        "scope": scope or {"visibility": "ORG", "department_ids": []},
        "items": [{"relative_path": path, "size": size} for path, size in items],
    }


def post_batch(client, org, data, **kwargs):
    return send(client, "post", api_url(org, "upload-batches/"), data, **kwargs)


def test_creating_a_batch_returns_201_with_documents_and_skipped(org, root, boss):
    response = post_batch(boss, org, payload(root, [("구매 규정/승인.pdf", 1000), ("메모.hwp", 10)]))

    assert response.status_code == 201
    data = body(response)
    assert set(data) == {"id", "status", "created_at", "documents", "skipped"}
    assert data["status"] == "OPEN"
    assert data["created_at"].endswith("Z")
    folder = Folder.objects.get(org=org, name="구매 규정")
    assert data["documents"] == [
        {
            "id": str(Document.objects.get(upload_batch_id=data["id"]).id),
            "relative_path": "구매 규정/승인.pdf",
            "title": "승인.pdf",
            "folder_id": str(folder.id),
        }
    ]
    assert data["skipped"] == [{"relative_path": "메모.hwp", "reason": "FILE_UNSUPPORTED_TYPE"}]


def test_the_same_key_replays_the_201_and_creates_nothing_more(org, root, boss):
    key = uuid.uuid4()
    data = payload(root, [("a.pdf", 10), ("폴더/b.md", 10)])

    first = post_batch(boss, org, data, key=key)
    second = post_batch(boss, org, data, key=key)

    assert (first.status_code, second.status_code) == (201, 201)
    assert body(first) == body(second)
    assert UploadBatch.objects.count() == 1
    assert Document.objects.count() == 2
    assert IdempotencyRecord.objects.filter(key=key).get().target_key == "collection"


def test_the_same_key_with_a_different_body_is_a_conflict(org, root, boss):
    key = uuid.uuid4()
    post_batch(boss, org, payload(root, [("a.pdf", 10)]), key=key)

    response = post_batch(boss, org, payload(root, [("b.pdf", 10)]), key=key)

    assert response.status_code == 409
    assert body(response)["code"] == "IDEMPOTENCY_KEY_CONFLICT"
    assert UploadBatch.objects.count() == 1


def test_a_missing_key_is_invalid_input(org, root, boss):
    response = post_batch(boss, org, payload(root, [("a.pdf", 10)]), key=None)

    assert response.status_code == 400
    assert body(response)["errors"][0]["field"] == "Idempotency-Key"


def test_the_scope_is_required(org, root, boss):
    data = payload(root, [("a.pdf", 10)])
    del data["scope"]

    response = post_batch(boss, org, data)

    assert response.status_code == 400
    assert body(response)["code"] == "INVALID_INPUT"
    assert any(error["field"] == "/scope" for error in body(response)["errors"])
    assert not UploadBatch.objects.exists()


@pytest.mark.parametrize(
    "mutate, field",
    [
        (lambda data: data.update(extra="x"), "/extra"),
        (lambda data: data["items"][0].update(size="10"), "/items/0/size"),
        (lambda data: data["items"][0].update(size=True), "/items/0/size"),
        (lambda data: data["items"][0].update(size=-1), "/items/0/size"),
        (lambda data: data["items"][0].pop("relative_path"), "/items/0/relative_path"),
        (lambda data: data["items"][0].update(relative_path=5), "/items/0/relative_path"),
        (lambda data: data.update(items="a.pdf"), "/items"),
        (lambda data: data.update(items=[]), "/items"),
        (lambda data: data.update(target_folder_id="not-a-uuid"), "/target_folder_id"),
        (lambda data: data["scope"].update(visibility="PUBLIC"), "/scope/visibility"),
        (lambda data: data["scope"].update(department_ids="x"), "/scope/department_ids"),
    ],
)
def test_request_shape_errors_are_invalid_input_with_a_json_pointer(org, root, boss, mutate, field):
    data = payload(root, [("a.pdf", 10)])
    mutate(data)

    response = post_batch(boss, org, data)

    assert response.status_code == 400
    assert body(response)["code"] == "INVALID_INPUT"
    assert field in {error["field"] for error in body(response)["errors"]}
    assert not UploadBatch.objects.exists()


def test_a_malformed_relative_path_is_invalid_input(org, root, boss):
    response = post_batch(boss, org, payload(root, [("../밖.pdf", 10)]))

    assert response.status_code == 400
    assert body(response)["errors"][0]["field"] == "/items/0/relative_path"


def test_over_the_file_limit_is_413_limit_exceeded_with_the_limit_kind(org, root, boss):
    response = post_batch(boss, org, payload(root, [(f"{number}.md", 10) for number in range(51)]))

    assert response.status_code == 413
    data = body(response)
    assert data["code"] == "LIMIT_EXCEEDED"
    assert data["limit_kind"] == "BATCH_FILES"
    assert data["next_action"] == "REPLACE_FILE"
    assert response["Content-Type"] == "application/problem+json"
    assert not UploadBatch.objects.exists()


def test_over_the_total_size_limit_is_413_with_batch_bytes(org, root, boss):
    items = [(f"{number}.pdf", 25 * MIB) for number in range(9)]

    response = post_batch(boss, org, payload(root, items))

    assert response.status_code == 413
    assert body(response)["limit_kind"] == "BATCH_BYTES"


def test_a_scope_outside_the_admins_management_is_403(org, root):
    mine, theirs = make_department(org, "구매팀"), make_department(org, "영업팀")
    client, _ = admin_client(org, "purchasing", mine)

    response = post_batch(client, org, payload(root, [("a.pdf", 10)], {"visibility": "DEPARTMENTS", "department_ids": [str(theirs.id)]}))

    assert response.status_code == 403
    assert body(response)["code"] == "SCOPE_NOT_ALLOWED"
    assert not UploadBatch.objects.exists()


def test_a_missing_target_folder_is_404(org, root, boss):
    data = payload(root, [("a.pdf", 10)])
    data["target_folder_id"] = str(uuid.uuid4())

    response = post_batch(boss, org, data)

    assert response.status_code == 404
    assert body(response)["code"] == "NOT_FOUND"


def test_members_cannot_create_batches_and_outsiders_get_404(org, root):
    member = make_user("member")
    make_membership(org, member, Role.MEMBER)
    stranger = make_user("stranger")
    make_membership(make_org("다른 조직"), stranger, Role.ADMIN)

    assert post_batch(logged_in_client("member"), org, payload(root, [("a.pdf", 10)])).status_code == 403
    assert post_batch(logged_in_client("stranger"), org, payload(root, [("a.pdf", 10)])).status_code == 404
    anonymous = new_client()
    assert send(anonymous, "post", api_url(org, "upload-batches/"), {}, token=csrf_token(anonymous)).status_code == 401


def test_an_admin_without_an_admin_scope_gets_403_role_required(org, root):
    from tests.factories import make_membership as membership

    user = make_user("scopeless")
    membership(org, user, Role.ADMIN)

    response = post_batch(logged_in_client("scopeless"), org, payload(root, [("a.pdf", 10)]))

    assert response.status_code == 403
    assert body(response)["code"] == "ROLE_REQUIRED"


def test_the_response_is_not_cacheable(org, root, boss):
    response = post_batch(boss, org, payload(root, [("a.pdf", 10)]))

    assert response["Cache-Control"] == "no-store"
