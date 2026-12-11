"""폴더 API(API 명세서 3절 폴더 행, 1절 쓰기 키·목록, 9절 오류). 모양, 역할 표, 멱등, 오류 코드를 HTTP로 확인한다."""

import json
import uuid

import pytest

from library.folders.models import Folder, FolderDepartment, Visibility
from organizations.models import AdminScope, Role
from tests.api_client import body, csrf_token, logged_in_client, new_client
from tests.factories import make_admin, make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


def folders_url(org, suffix=""):
    return f"/api/v1/organizations/{org.id}/folders/{suffix}"


def send(client, method, url, data=None, key="new", token=None):
    headers = {"HTTP_X_CSRFTOKEN": token or csrf_token(client)}
    if key == "new":
        key = uuid.uuid4()
    if key is not None:
        headers["HTTP_IDEMPOTENCY_KEY"] = str(key)
    payload = json.dumps(data) if data is not None else None
    return getattr(client, method)(url, data=payload, content_type="application/json", **headers)


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


@pytest.fixture
def boss(org):
    make_admin(org, username="boss")
    return logged_in_client("boss")


def department_admin(org, username="dept-admin", *departments):
    departments = departments or (make_department(org),)
    make_admin(org, *departments, username=username)
    return logged_in_client(username), departments


def create(client, org, parent, name, **extra):
    return send(client, "post", folders_url(org), {"parent_id": str(parent.id), "name": name, **extra})


# --- 읽기 ---


def test_listing_without_a_parent_returns_only_the_organization_root(org, root, boss):
    make_folder(org, name="하위 폴더")

    response = boss.get(folders_url(org))

    assert response.status_code == 200
    assert body(response) == {
        "count": 1,
        "next": None,
        "previous": None,
        "results": [
            {
                "id": str(root.id),
                "parent_id": None,
                "name": "가상조직",
                "has_children": True,
                "default_scope": {"visibility": "ORG", "department_ids": []},
                "created_by_user_id": None,
            }
        ],
    }


def test_listing_with_a_parent_returns_only_its_live_direct_children_sorted_by_name(org, root, boss):
    from django.utils import timezone

    creator = make_user("maker")
    make_membership(org, creator, Role.MEMBER)
    sales = make_department(org)
    child_b = make_folder(org, name="나 폴더", created_by_user=creator, visibility=Visibility.DEPARTMENTS)
    FolderDepartment.objects.create(org=org, folder=child_b, department=sales)
    child_a = make_folder(org, name="가 폴더")
    make_folder(org, parent=child_a, name="손자")
    gone = make_folder(org, name="지운 폴더")
    Folder.objects.filter(id=gone.id).update(deleted_at=timezone.now())

    response = boss.get(folders_url(org) + f"?parent_id={root.id}")

    results = body(response)["results"]
    assert [item["name"] for item in results] == ["가 폴더", "나 폴더"]
    assert [item["has_children"] for item in results] == [True, False]
    assert results[1]["default_scope"] == {"visibility": "DEPARTMENTS", "department_ids": [str(sales.id)]}
    assert results[1]["created_by_user_id"] == str(creator.id)


def test_listing_is_paginated(org, root, boss):
    for number in range(3):
        make_folder(org, name=f"폴더{number}")

    response = boss.get(folders_url(org) + f"?parent_id={root.id}&page_size=2&page=2")

    data = body(response)
    assert (data["count"], data["next"], data["previous"], len(data["results"])) == (3, None, 1, 1)


def test_a_missing_hidden_deleted_or_foreign_parent_is_an_empty_list_with_the_same_body(org, boss):
    from django.utils import timezone

    foreign = make_folder(make_org(), name="남의 폴더")
    deleted = make_folder(org, name="지운 폴더")
    Folder.objects.filter(id=deleted.id).update(deleted_at=timezone.now())

    responses = [boss.get(folders_url(org) + f"?parent_id={pid}") for pid in (uuid.uuid4(), foreign.id, deleted.id)]

    assert {response.status_code for response in responses} == {200}
    assert len({response.content for response in responses}) == 1  # 바이트 단위로 같다
    assert body(responses[0]) == {"count": 0, "next": None, "previous": None, "results": []}


def test_a_malformed_parent_id_is_invalid_input(org, boss):
    response = boss.get(folders_url(org) + "?parent_id=not-a-uuid")

    assert response.status_code == 400
    assert body(response)["code"] == "INVALID_INPUT"
    assert body(response)["errors"][0]["field"] == "/parent_id"


# --- 만들기 ---


def test_creating_a_folder_returns_201_with_the_folder(org, root, boss):
    response = create(boss, org, root, "  구매 규정  ")

    assert response.status_code == 201
    data = body(response)
    folder = Folder.objects.get(id=data["id"])
    assert folder.name == "구매 규정"
    assert data == {
        "id": str(folder.id),
        "parent_id": str(root.id),
        "name": "구매 규정",
        "has_children": False,
        "default_scope": {"visibility": "ORG", "department_ids": []},
        "created_by_user_id": str(folder.created_by_user_id),
    }


def test_creating_with_a_default_scope_stores_it(org, root, boss):
    sales = make_department(org)

    response = create(boss, org, root, "영업", default_scope={"visibility": "DEPARTMENTS", "department_ids": [str(sales.id)]})

    assert response.status_code == 201
    assert body(response)["default_scope"] == {"visibility": "DEPARTMENTS", "department_ids": [str(sales.id)]}


def test_a_create_needs_an_idempotency_key(org, root, boss):
    response = send(boss, "post", folders_url(org), {"parent_id": str(root.id), "name": "키 없음"}, key=None)

    assert response.status_code == 400
    assert body(response)["errors"][0]["field"] == "Idempotency-Key"
    assert not Folder.objects.filter(name="키 없음").exists()


def test_the_same_key_and_body_replays_the_first_201_without_a_second_folder(org, root, boss):
    key = uuid.uuid4()
    first = send(boss, "post", folders_url(org), {"parent_id": str(root.id), "name": "한 번만"}, key=key)

    second = send(boss, "post", folders_url(org), {"parent_id": str(root.id), "name": "한 번만"}, key=key)

    assert (first.status_code, second.status_code) == (201, 201)
    assert body(first) == body(second)
    assert Folder.objects.filter(org=org, name="한 번만").count() == 1


def test_the_same_key_with_another_body_is_a_key_conflict(org, root, boss):
    key = uuid.uuid4()
    send(boss, "post", folders_url(org), {"parent_id": str(root.id), "name": "처음"}, key=key)

    response = send(boss, "post", folders_url(org), {"parent_id": str(root.id), "name": "다른 이름"}, key=key)

    assert response.status_code == 409
    assert body(response)["code"] == "IDEMPOTENCY_KEY_CONFLICT"


@pytest.mark.parametrize(
    "payload, field",
    [
        ({"name": "부모 없음"}, "/parent_id"),
        ({"parent_id": "not-a-uuid", "name": "잘못된 부모"}, "/parent_id"),
        ({"parent_id": "ROOT"}, "/name"),
        ({"parent_id": "ROOT", "name": "   "}, "/name"),
        ({"parent_id": "ROOT", "name": "가" * 201}, "/name"),
        ({"parent_id": "ROOT", "name": "위/아래"}, "/name"),
        ({"parent_id": "ROOT", "name": "줄\n바꿈"}, "/name"),
        ({"parent_id": "ROOT", "name": "다음 줄\u0085끊김"}, "/name"),  # Cc (NEL)
        ({"parent_id": "ROOT", "name": "줄\u2028구분"}, "/name"),  # Zl
        ({"parent_id": "ROOT", "name": "문단\u2029구분"}, "/name"),  # Zp
        ({"parent_id": "ROOT", "name": "방향\u202e뒤집기"}, "/name"),  # Cf (bidi override)
        ({"parent_id": "ROOT", "name": "폭 없는\u200b공백"}, "/name"),  # Cf (zero width space)
        ({"parent_id": "0123456789abcdef0123456789abcdef", "name": "하이픈 없는 부모"}, "/parent_id"),
        ({"parent_id": "ROOT", "name": "하이픈 없는 부서", "default_scope": {"visibility": "DEPARTMENTS", "department_ids": ["0123456789abcdef0123456789abcdef"]}}, "/default_scope/department_ids/0"),
        ({"parent_id": "ROOT", "name": 123}, "/name"),
        ({"parent_id": "ROOT", "name": "범위", "default_scope": {"visibility": "PUBLIC"}}, "/default_scope/visibility"),
        ({"parent_id": "ROOT", "name": "범위", "default_scope": {"visibility": "DEPARTMENTS", "department_ids": []}}, "/default_scope/department_ids"),
        ({"parent_id": "ROOT", "name": "범위", "default_scope": {"visibility": "ORG", "department_ids": ["x"]}}, "/default_scope/department_ids/0"),
    ],
)
def test_invalid_create_bodies_are_400_with_the_field_pointer(org, root, boss, payload, field):
    payload = {key: (str(root.id) if value == "ROOT" else value) for key, value in payload.items()}

    response = send(boss, "post", folders_url(org), payload)

    assert response.status_code == 400
    assert body(response)["code"] == "INVALID_INPUT"
    assert field in [error["field"] for error in body(response)["errors"]]


def test_a_name_conflict_is_409_folder_name_conflict(org, root, boss):
    create(boss, org, root, "중복")

    response = create(boss, org, root, "중복")

    assert response.status_code == 409
    assert response["Content-Type"] == "application/problem+json"
    assert body(response)["code"] == "FOLDER_NAME_CONFLICT"


def test_a_hyphenless_new_parent_id_is_400_like_the_query_and_path_ids(org, root, boss):
    source = Folder.objects.get(id=body(create(boss, org, root, "원본"))["id"])

    response = send(
        boss, "post", folders_url(org, f"{source.id}/move/"), {"new_parent_id": str(root.id).replace("-", "")}
    )

    assert response.status_code == 400
    assert body(response)["errors"][0]["field"] == "/new_parent_id"


def test_an_uppercase_hyphenated_uuid_is_still_accepted_in_a_body(org, root, boss):
    response = send(boss, "post", folders_url(org), {"parent_id": str(root.id).upper(), "name": "대문자 부모"})

    assert response.status_code == 201


def test_a_missing_foreign_or_deleted_parent_is_404(org, boss):
    foreign = make_folder(make_org(), name="남의 폴더")

    for parent_id in (uuid.uuid4(), foreign.id):
        response = send(boss, "post", folders_url(org), {"parent_id": str(parent_id), "name": "아래"})
        assert response.status_code == 404
        assert body(response)["code"] == "NOT_FOUND"


def test_a_department_admin_creating_outside_its_scope_gets_403_scope_not_allowed(org, root):
    client, _ = department_admin(org)

    whole_org = create(client, org, root, "전체", default_scope={"visibility": "ORG", "department_ids": []})
    other = make_department(org)
    other_department = create(
        client, org, root, "남의 부서", default_scope={"visibility": "DEPARTMENTS", "department_ids": [str(other.id)]}
    )

    assert [whole_org.status_code, other_department.status_code] == [403, 403]
    assert {body(whole_org)["code"], body(other_department)["code"]} == {"SCOPE_NOT_ALLOWED"}


def test_a_department_admin_default_scope_falls_back_to_its_own_department(org, root):
    client, (department,) = department_admin(org)

    response = create(client, org, root, "기본 범위")

    assert response.status_code == 201
    assert body(response)["default_scope"] == {"visibility": "DEPARTMENTS", "department_ids": [str(department.id)]}


# --- 이름 바꾸기, 기본 범위 바꾸기 ---


def test_patch_renames_the_folder_and_keeps_the_path(org, root, boss):
    folder = Folder.objects.get(id=body(create(boss, org, root, "옛 이름"))["id"])
    path = folder.path

    response = send(boss, "patch", folders_url(org, f"{folder.id}/"), {"name": "새 이름"})

    assert response.status_code == 200
    assert body(response)["name"] == "새 이름"
    folder.refresh_from_db()
    assert folder.path == path


def test_patch_changes_the_default_scope_for_org_all(org, root, boss):
    folder = Folder.objects.get(id=body(create(boss, org, root, "범위"))["id"])
    sales = make_department(org)

    response = send(
        boss,
        "patch",
        folders_url(org, f"{folder.id}/"),
        {"default_scope": {"visibility": "DEPARTMENTS", "department_ids": [str(sales.id)]}},
    )

    assert response.status_code == 200
    assert body(response)["default_scope"] == {"visibility": "DEPARTMENTS", "department_ids": [str(sales.id)]}


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"name": "둘 다", "default_scope": {"visibility": "ORG", "department_ids": []}},
        {"name": "허용 안 되는 필드", "parent_id": "x"},
        {"path": "a.b"},
    ],
)
def test_patch_takes_exactly_one_of_name_or_default_scope_and_nothing_else(org, root, boss, payload):
    folder = Folder.objects.get(id=body(create(boss, org, root, "대상"))["id"])

    response = send(boss, "patch", folders_url(org, f"{folder.id}/"), payload)

    assert response.status_code == 400
    assert body(response)["code"] == "INVALID_INPUT"


def test_renaming_the_root_is_400_and_a_conflict_is_409(org, root, boss):
    create(boss, org, root, "이미 있음")
    other = Folder.objects.get(id=body(create(boss, org, root, "다른 폴더"))["id"])

    root_response = send(boss, "patch", folders_url(org, f"{root.id}/"), {"name": "루트 이름"})
    conflict = send(boss, "patch", folders_url(org, f"{other.id}/"), {"name": "이미 있음"})

    assert (root_response.status_code, body(root_response)["code"]) == (400, "INVALID_INPUT")
    assert (conflict.status_code, body(conflict)["code"]) == (409, "FOLDER_NAME_CONFLICT")


def test_a_department_admin_renames_only_its_own_folders_and_never_changes_scopes(org, root, boss):
    client, (department,) = department_admin(org)
    mine = Folder.objects.get(id=body(create(client, org, root, "내 폴더"))["id"])
    theirs = Folder.objects.get(id=body(create(boss, org, root, "남의 폴더"))["id"])

    own = send(client, "patch", folders_url(org, f"{mine.id}/"), {"name": "내 폴더 새 이름"})
    other = send(client, "patch", folders_url(org, f"{theirs.id}/"), {"name": "가로채기"})
    scope = send(
        client,
        "patch",
        folders_url(org, f"{mine.id}/"),
        {"default_scope": {"visibility": "DEPARTMENTS", "department_ids": [str(department.id)]}},
    )

    assert own.status_code == 200
    assert (other.status_code, body(other)["code"]) == (403, "ROLE_REQUIRED")
    assert (scope.status_code, body(scope)["code"]) == (403, "ROLE_REQUIRED")


def test_patching_a_missing_folder_or_a_malformed_id_is_404(org, boss):
    missing = send(boss, "patch", folders_url(org, f"{uuid.uuid4()}/"), {"name": "없음"})
    malformed = send(boss, "patch", folders_url(org, "not-a-uuid/"), {"name": "없음"})

    assert (missing.status_code, malformed.status_code) == (404, 404)
    assert body(missing)["code"] == body(malformed)["code"] == "NOT_FOUND"


# --- 옮기기 ---


def test_move_returns_200_with_the_moved_folder(org, root, boss):
    source = Folder.objects.get(id=body(create(boss, org, root, "원본"))["id"])
    target = Folder.objects.get(id=body(create(boss, org, root, "대상"))["id"])

    response = send(boss, "post", folders_url(org, f"{source.id}/move/"), {"new_parent_id": str(target.id)})

    assert response.status_code == 200
    assert body(response)["parent_id"] == str(target.id)
    source.refresh_from_db()
    assert source.path.startswith(target.path + ".")


def test_move_errors(org, root, boss):
    source = Folder.objects.get(id=body(create(boss, org, root, "원본"))["id"])
    inner = Folder.objects.get(id=body(create(boss, org, source, "안쪽"))["id"])
    target = Folder.objects.get(id=body(create(boss, org, root, "대상"))["id"])
    create(boss, org, target, "원본")  # 이름 충돌 준비

    def move(folder, new_parent_id):
        return send(boss, "post", folders_url(org, f"{folder.id}/move/"), {"new_parent_id": str(new_parent_id)})

    cycle = move(source, inner.id)
    into_itself = move(source, source.id)
    root_move = move(root, target.id)
    conflict = move(source, target.id)
    missing = move(source, uuid.uuid4())
    no_body = send(boss, "post", folders_url(org, f"{source.id}/move/"), {})

    assert [(r.status_code, body(r)["code"]) for r in (cycle, into_itself, root_move)] == [(400, "INVALID_INPUT")] * 3
    # 자기·하위로 옮기기는 본문의 new_parent_id 탓이고, 루트 옮기기는 요청 전체의 문제라 field가 빈 문자열(객체 수준)이다.
    assert [body(r)["errors"][0]["field"] for r in (cycle, into_itself, root_move)] == ["/new_parent_id", "/new_parent_id", ""]
    assert (conflict.status_code, body(conflict)["code"]) == (409, "FOLDER_NAME_CONFLICT")
    assert (missing.status_code, body(missing)["code"]) == (404, "NOT_FOUND")
    assert (no_body.status_code, body(no_body)["code"]) == (400, "INVALID_INPUT")


def test_a_department_admin_cannot_move(org, root, boss):
    client, (department,) = department_admin(org)
    mine = Folder.objects.get(id=body(create(client, org, root, "내 폴더"))["id"])
    target = Folder.objects.get(id=body(create(boss, org, root, "대상"))["id"])

    response = send(client, "post", folders_url(org, f"{mine.id}/move/"), {"new_parent_id": str(target.id)})

    assert (response.status_code, body(response)["code"]) == (403, "ROLE_REQUIRED")


# --- 지우기 ---


def test_delete_soft_deletes_an_empty_folder_and_the_name_can_be_reused(org, root, boss):
    folder = Folder.objects.get(id=body(create(boss, org, root, "지울 폴더"))["id"])

    response = send(boss, "delete", folders_url(org, f"{folder.id}/"))

    assert response.status_code == 200
    folder.refresh_from_db()
    assert body(response) == {"id": str(folder.id), "deleted_at": folder.deleted_at.isoformat().replace("+00:00", "Z")}
    assert create(boss, org, root, "지울 폴더").status_code == 201


def test_delete_refuses_a_folder_with_children_with_the_counts(org, root, boss):
    folder = Folder.objects.get(id=body(create(boss, org, root, "내용 있음"))["id"])
    create(boss, org, folder, "하나")
    create(boss, org, folder, "둘")

    response = send(boss, "delete", folders_url(org, f"{folder.id}/"))

    assert response.status_code == 409
    assert response["Content-Type"] == "application/problem+json"
    data = body(response)
    assert data["code"] == "FOLDER_NOT_EMPTY"
    assert (data["child_folder_count"], data["document_count"]) == (2, 0)


def test_delete_root_is_400_and_department_admin_is_403(org, root, boss):
    client, _ = department_admin(org)
    folder = Folder.objects.get(id=body(create(boss, org, root, "대상"))["id"])

    root_response = send(boss, "delete", folders_url(org, f"{root.id}/"))
    forbidden = send(client, "delete", folders_url(org, f"{folder.id}/"))

    assert (root_response.status_code, body(root_response)["code"]) == (400, "INVALID_INPUT")
    assert body(root_response)["errors"][0]["field"] == ""
    assert (forbidden.status_code, body(forbidden)["code"]) == (403, "ROLE_REQUIRED")


def test_delete_needs_an_idempotency_key_and_replays(org, root, boss):
    folder = Folder.objects.get(id=body(create(boss, org, root, "대상"))["id"])
    key = uuid.uuid4()

    missing_key = send(boss, "delete", folders_url(org, f"{folder.id}/"), key=None)
    first = send(boss, "delete", folders_url(org, f"{folder.id}/"), key=key)
    again = send(boss, "delete", folders_url(org, f"{folder.id}/"), key=key)

    assert missing_key.status_code == 400
    assert (first.status_code, again.status_code) == (200, 200)
    assert body(first) == body(again)


# --- 역할과 접근 ---


@pytest.mark.parametrize("role", [Role.MEMBER, Role.DEMO])
def test_member_and_demo_read_the_tree_but_every_write_is_403(org, root, role):
    # 읽기(GET folders/)는 모든 역할이고 가시성은 search.visible_folders다(이슈 7). 쓰기는 ADMIN만이라 403이다.
    user = make_user(f"reader-{role}")
    make_membership(org, user, role)
    client = logged_in_client(user.username)
    folder = make_folder(org, name="대상")

    assert client.get(folders_url(org)).status_code == 200
    responses = [
        send(client, "post", folders_url(org), {"parent_id": str(root.id), "name": "쓰기"}),
        send(client, "patch", folders_url(org, f"{folder.id}/"), {"name": "쓰기"}),
        send(client, "post", folders_url(org, f"{folder.id}/move/"), {"new_parent_id": str(root.id)}),
        send(client, "delete", folders_url(org, f"{folder.id}/")),
    ]

    assert [r.status_code for r in responses] == [403] * 4
    assert {body(r)["code"] for r in responses} == {"ROLE_REQUIRED"}


def test_an_unauthenticated_request_is_401_and_a_foreign_organization_is_404(org, boss):
    anonymous = new_client().get(folders_url(org))
    other_org = make_org()

    foreign = boss.get(folders_url(other_org))

    assert (anonymous.status_code, body(anonymous)["code"]) == (401, "AUTH_REQUIRED")
    assert (foreign.status_code, body(foreign)["code"]) == (404, "NOT_FOUND")


def test_a_write_without_a_csrf_token_is_refused(org, root, boss):
    response = boss.post(
        folders_url(org),
        data=json.dumps({"parent_id": str(root.id), "name": "토큰 없음"}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )

    assert (response.status_code, body(response)["code"]) == (403, "CSRF_FAILED")


def test_an_admin_without_any_management_scope_can_read_but_not_write(org, root):
    make_membership(org, make_user("no-scope"), Role.ADMIN)
    client = logged_in_client("no-scope")

    read = client.get(folders_url(org))
    write = create(client, org, root, "권한 없음")

    assert read.status_code == 200
    assert (write.status_code, body(write)["code"]) == (403, "ROLE_REQUIRED")


def test_a_replay_after_losing_the_management_scope_is_refused_not_replayed(org, root):
    make_admin(org, username="shrinking")
    client = logged_in_client("shrinking")
    key = uuid.uuid4()
    first = send(client, "post", folders_url(org), {"parent_id": str(root.id), "name": "처음"}, key=key)
    AdminScope.objects.filter(org=org, user__username="shrinking").delete()

    replay = send(client, "post", folders_url(org), {"parent_id": str(root.id), "name": "처음"}, key=key)

    assert first.status_code == 201
    assert (replay.status_code, body(replay)["code"]) == (403, "ROLE_REQUIRED")


def test_a_folder_response_never_contains_the_path(org, root, boss):
    response = create(boss, org, root, "경로 비노출")

    assert "path" not in body(response)
    assert "path" not in body(boss.get(folders_url(org)))["results"][0]


# --- 업무 409의 멱등 재생 ---


def test_a_stored_name_conflict_is_replayed_even_after_the_clash_is_gone(org, root, boss):
    blocker = Folder.objects.get(id=body(create(boss, org, root, "겹치는 이름"))["id"])
    key = uuid.uuid4()
    payload = {"parent_id": str(root.id), "name": "겹치는 이름"}
    first = send(boss, "post", folders_url(org), payload, key=key)
    send(boss, "delete", folders_url(org, f"{blocker.id}/"))  # 충돌 원인을 치운다

    again = send(boss, "post", folders_url(org), payload, key=key)

    assert (first.status_code, again.status_code) == (409, 409)
    assert body(again)["code"] == "FOLDER_NAME_CONFLICT"
    assert Folder.objects.filter(org=org, name="겹치는 이름", deleted_at__isnull=True).count() == 0
    # 새 키로 보내면 새 요청이다.
    assert send(boss, "post", folders_url(org), payload).status_code == 201


def test_a_stored_folder_not_empty_is_replayed_even_after_the_folder_is_emptied(org, root, boss):
    folder = Folder.objects.get(id=body(create(boss, org, root, "내용 있음"))["id"])
    child = Folder.objects.get(id=body(create(boss, org, folder, "하위"))["id"])
    key = uuid.uuid4()
    first = send(boss, "delete", folders_url(org, f"{folder.id}/"), key=key)
    send(boss, "delete", folders_url(org, f"{child.id}/"))  # 비운다

    again = send(boss, "delete", folders_url(org, f"{folder.id}/"), key=key)

    assert (first.status_code, again.status_code) == (409, 409)
    assert body(again)["code"] == "FOLDER_NOT_EMPTY"
    assert (body(again)["child_folder_count"], body(again)["document_count"]) == (1, 0)
    folder.refresh_from_db()
    assert folder.deleted_at is None
    # 새 키로 보내면 이제 지워진다.
    assert send(boss, "delete", folders_url(org, f"{folder.id}/")).status_code == 200
