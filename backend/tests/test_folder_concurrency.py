"""폴더 동시성: 실제 PostgreSQL 트랜잭션과 연결 여러 개로 확인한다(모의 없음). KH05 폴더 부분, 확장 D30·D41, 시스템 아키텍처 6.1.

각 스레드는 자기 DB 연결을 쓰고 끝나면 닫는다. 순환과 `path` 정합은 tests/folder_helpers.path_violations가 센다.
"""

import random
import threading
import time
import uuid

import pytest
from django.db import connection, connections, transaction
from django.db.utils import OperationalError
from rest_framework.exceptions import NotFound

from config.api_exceptions import InvalidInput, ProblemError
from library.folders.authority import admin_authority
from library.folders.models import Folder
from library.folders.paths import child_path, label_of
from library.folders.services import (
    create_folder,
    delete_folder,
    lock_organization_tree,
    move_folder,
    rename_folder,
)
from organizations.models import Membership
from tests.factories import make_admin, make_org
from tests.folder_helpers import path_violations

pytestmark = pytest.mark.django_db(transaction=True)


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


@pytest.fixture
def org():
    return make_org("동시성 조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


@pytest.fixture
def admin(org):
    return authority_of(make_admin(org))


def outcome(call):
    """call()의 결과나 예외를 값으로 돌려준다. 업무 예외는 코드 이름으로, 그 밖의 예외는 그대로(시험이 실패로 본다)."""
    try:
        return ("ok", call())
    except ProblemError as exc:
        return (exc.problem_code, None)
    except InvalidInput:
        return ("INVALID_INPUT", None)
    except NotFound:
        return ("NOT_FOUND", None)


def run_together(calls):
    """calls를 스레드마다 하나씩, 장벽으로 동시에 출발시켜 결과 목록(입력 순서)을 돌려준다."""
    barrier = threading.Barrier(len(calls))
    results = [None] * len(calls)

    def runner(index, call):
        try:
            barrier.wait()
            results[index] = outcome(call)
        except BaseException as exc:  # 교착(OperationalError) 등 예상 밖 예외도 결과로 남겨 시험이 보게 한다
            results[index] = ("CRASH", exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=runner, args=(i, c)) for i, c in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive(), "스레드가 끝나지 않았다(교착 의심)"
    return results


def codes(results):
    return sorted(code for code, _ in results)


# --- 만들기 ---


def test_simultaneous_creates_of_the_same_name_leave_exactly_one_folder(org, root, admin):
    results = run_together([lambda: create_folder(admin, root.id, "같은 이름") for _ in range(8)])

    assert codes(results) == ["FOLDER_NAME_CONFLICT"] * 7 + ["ok"]
    assert Folder.objects.filter(org=org, parent=root, name="같은 이름", deleted_at__isnull=True).count() == 1
    assert path_violations(org.id) == (0, 0, 0)


def test_simultaneous_creates_of_different_names_all_succeed_with_consistent_paths(org, root, admin):
    results = run_together([lambda n=n: create_folder(admin, root.id, f"폴더{n}") for n in range(10)])

    assert codes(results) == ["ok"] * 10
    assert Folder.objects.filter(org=org, parent=root).count() == 10
    assert path_violations(org.id) == (0, 0, 0)


def test_a_create_racing_a_rename_to_the_same_name_ends_with_one_winner(org, root, admin):
    victim = create_folder(admin, root.id, "바꿀 폴더")
    for round_number in range(12):
        name = f"경합{round_number}"
        results = run_together(
            [lambda name=name: create_folder(admin, root.id, name), lambda name=name: rename_folder(admin, victim.id, name)]
        )

        assert codes(results) == ["FOLDER_NAME_CONFLICT", "ok"], results
        assert Folder.objects.filter(org=org, parent=root, name=name, deleted_at__isnull=True).count() == 1
        rename_folder(admin, victim.id, f"바꿀 폴더{round_number}")  # 다음 판을 위해 비킨다 (이미 이름이 같으면 무변화)
    assert path_violations(org.id) == (0, 0, 0)


# --- 교차 옮기기 ---


def test_crossed_moves_let_only_one_succeed_and_never_make_a_cycle(org, root, admin):
    for round_number in range(15):
        first = create_folder(admin, root.id, f"가{round_number}")
        second = create_folder(admin, root.id, f"나{round_number}")

        results = run_together(
            [lambda: move_folder(admin, first.id, second.id), lambda: move_folder(admin, second.id, first.id)]
        )

        assert codes(results) == ["INVALID_INPUT", "ok"], results
        assert path_violations(org.id) == (0, 0, 0)


def test_crossed_moves_between_deep_nodes_never_make_a_cycle(org, root, admin):
    # 깊은 노드끼리 서로의 하위로 옮기는 경합. 어느 쪽이 먼저든 하나만 성공한다.
    left = create_folder(admin, root.id, "왼쪽")
    left_leaf = create_folder(admin, create_folder(admin, left.id, "왼1").id, "왼2")
    right = create_folder(admin, root.id, "오른쪽")
    right_leaf = create_folder(admin, create_folder(admin, right.id, "오1").id, "오2")

    results = run_together(
        [lambda: move_folder(admin, left.id, right_leaf.id), lambda: move_folder(admin, right.id, left_leaf.id)]
    )

    assert codes(results) == ["INVALID_INPUT", "ok"], results
    assert path_violations(org.id) == (0, 0, 0)


def test_a_move_waits_for_a_create_in_flight_under_its_subtree_and_carries_the_new_child(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    inner = create_folder(admin, source.id, "안쪽")
    target = create_folder(admin, root.id, "대상")
    mover = []

    with transaction.atomic():
        # 만들기가 진행 중이다: 부모(안쪽) 행을 잠그고 경로를 읽었다. 아직 커밋하지 않았다.
        parent = Folder.objects.select_for_update().get(id=inner.id)
        thread = threading.Thread(
            target=lambda: (mover.append(outcome(lambda: move_folder(admin, source.id, target.id))), connections.close_all())
        )
        thread.start()
        time.sleep(0.6)
        assert thread.is_alive(), "옮기기가 진행 중인 만들기를 기다리지 않았다"
        child_id = uuid.uuid4()
        Folder.objects.create(
            id=child_id, org=org, parent=parent, path=child_path(parent.path, child_id), name="끼어든 하위"
        )
    thread.join(timeout=30)

    assert mover == [("ok", mover[0][1])]
    moved_child = Folder.objects.get(id=child_id)
    assert moved_child.path == f"{target.path}.{label_of(source.id)}.{label_of(inner.id)}.{label_of(child_id)}"
    assert path_violations(org.id) == (0, 0, 0)


def test_a_create_waits_for_a_move_in_flight_and_reads_the_new_parent_path(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    inner = create_folder(admin, source.id, "안쪽")
    target = create_folder(admin, root.id, "대상")
    created = []

    with transaction.atomic():
        # 옮기기가 진행 중이다: 조직 잠금과 하위 행 잠금을 쥔 채 아직 커밋하지 않았다.
        move_folder(admin, source.id, target.id)
        thread = threading.Thread(
            target=lambda: (created.append(outcome(lambda: create_folder(admin, inner.id, "기다린 하위"))), connections.close_all())
        )
        thread.start()
        time.sleep(0.6)
        assert thread.is_alive(), "만들기가 진행 중인 옮기기를 기다리지 않았다"
    thread.join(timeout=30)

    assert created[0][0] == "ok"
    child = created[0][1]
    assert child.path == f"{target.path}.{label_of(source.id)}.{label_of(inner.id)}.{label_of(child.id)}"
    assert path_violations(org.id) == (0, 0, 0)


# --- 지우기와 만들기 ---


def test_a_delete_racing_a_create_never_leaves_a_live_child_under_a_deleted_folder(org, root, admin):
    for round_number in range(15):
        folder = create_folder(admin, root.id, f"경합{round_number}")

        results = run_together(
            [lambda: delete_folder(admin, folder.id), lambda: create_folder(admin, folder.id, "하위")]
        )

        folder.refresh_from_db()
        live_children = Folder.objects.filter(parent=folder, deleted_at__isnull=True).count()
        if folder.deleted_at is not None:
            assert live_children == 0, results
        else:
            assert live_children == 1 and codes(results) == ["FOLDER_NOT_EMPTY", "ok"], results
    assert path_violations(org.id) == (0, 0, 0)


# --- 잠금 순서(6.1 1~2번) ---


def test_a_move_waits_on_the_organization_lock_held_by_another_transaction(org, root, admin):
    source = create_folder(admin, root.id, "원본")
    target = create_folder(admin, root.id, "대상")
    moved = []

    with transaction.atomic():
        lock_organization_tree(org.id)  # 다른 옮기기·지우기가 쥐고 있는 상황
        thread = threading.Thread(
            target=lambda: (moved.append(outcome(lambda: move_folder(admin, source.id, target.id))), connections.close_all())
        )
        thread.start()
        time.sleep(0.6)
        assert thread.is_alive(), "옮기기가 조직 잠금을 기다리지 않았다"
    thread.join(timeout=30)

    assert moved[0][0] == "ok"


def test_a_create_does_not_wait_on_the_organization_lock(org, root, admin):
    created = []

    with transaction.atomic():
        lock_organization_tree(org.id)
        thread = threading.Thread(
            target=lambda: (created.append(outcome(lambda: create_folder(admin, root.id, "잠금과 무관"))), connections.close_all())
        )
        thread.start()
        thread.join(timeout=10)
        assert not thread.is_alive(), "만들기가 조직 잠금에 막혔다(만들기는 부모 행 잠금만 쓴다)"

    assert created[0][0] == "ok"


def test_mixed_folder_operations_from_many_connections_neither_deadlock_nor_break_the_tree(org, root, admin):
    # 만들기, 옮기기, 이름 바꾸기, 지우기를 작은 트리에 마구 섞어 던진다. 교착(40P01)이나 제약 위반이 나면 실패다.
    base = [create_folder(admin, root.id, f"기준{n}") for n in range(6)]
    for folder in list(base):
        base.append(create_folder(admin, folder.id, f"{folder.name}-자식"))
    ids = [folder.id for folder in base]
    stop_at = time.monotonic() + 8
    failures = []

    def worker(seed):
        rng = random.Random(seed)
        try:
            while time.monotonic() < stop_at:
                kind = rng.choice(["create", "move", "move", "rename", "delete"])
                a, b = rng.choice(ids), rng.choice(ids)
                if kind == "create":
                    call = lambda: create_folder(admin, a, f"새{rng.randrange(1000)}")
                elif kind == "move":
                    call = lambda: move_folder(admin, a, b)
                elif kind == "rename":
                    call = lambda: rename_folder(admin, a, f"이름{rng.randrange(1000)}")
                else:
                    call = lambda: delete_folder(admin, a)
                result = outcome(call)
                assert result[0] in {"ok", "FOLDER_NAME_CONFLICT", "FOLDER_NOT_EMPTY", "INVALID_INPUT", "NOT_FOUND"}
        except BaseException as exc:
            failures.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(seed,)) for seed in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=90)
        assert not thread.is_alive(), "스레드가 끝나지 않았다(교착 의심)"

    assert failures == []
    assert path_violations(org.id) == (0, 0, 0)


# --- HTTP 경로에서도 같다(세션 둘, 서로 다른 멱등 키) ---


def test_two_http_creates_of_the_same_name_give_one_201_and_one_409(org, root, admin):
    import json

    from tests.api_client import csrf_token, logged_in_client

    make_admin(org, username="http-boss")
    clients = [logged_in_client("http-boss"), logged_in_client("http-boss")]
    tokens = [csrf_token(client) for client in clients]
    url = f"/api/v1/organizations/{org.id}/folders/"

    def send(client, token):
        return lambda: client.post(
            url,
            data=json.dumps({"parent_id": str(root.id), "name": "동시 HTTP"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        ).status_code

    results = run_together([send(client, token) for client, token in zip(clients, tokens)])

    assert sorted(value for _, value in results) == [201, 409]
    assert Folder.objects.filter(org=org, parent=root, name="동시 HTTP").count() == 1
    assert path_violations(org.id) == (0, 0, 0)
