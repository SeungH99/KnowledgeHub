"""매일 정리의 문서 탐색기 몫 ③(시스템 아키텍처 5.6·8.1, 확장 D26): 하위 문서가 모두 물리 정리된 소프트 삭제 폴더의 물리 삭제. 문서 정리 뒤에 한다.

폴더 행의 물리 삭제는 DELETE 문 안에서 "아직 소프트 삭제 상태이고, 하위 폴더가 없고, 문서가 없다"를 다시 확인한다. 문서를 모아 둔 목록(`occupancy`)은 후보를 줄이는 용도일 뿐이다.
"""

import threading
import time
from datetime import timedelta

import pytest
from django.db import connections, transaction
from django.utils import timezone

from library.cleanup import documents, folders
from library.folders import occupancy, services
from library.folders.models import Folder, FolderDepartment
from library.folders.services import lock_organization_tree
from tests.document_helpers import make_document
from tests.factories import make_department, make_folder, make_org

pytestmark = pytest.mark.django_db

WAIT = 0.8


@pytest.fixture
def org():
    return make_org("정리 조직")


def soft_delete(*folder_list):
    Folder.objects.filter(pk__in=[folder.pk for folder in folder_list]).update(deleted_at=timezone.now() - timedelta(days=1))


def exists(folder):
    return Folder.objects.filter(pk=folder.pk).exists()


def test_empty_soft_deleted_folders_of_every_organization_are_purged_and_live_ones_stay(org):
    other = make_org("다른 조직")
    gone, other_gone = make_folder(org), make_folder(other)
    live = make_folder(org)
    soft_delete(gone, other_gone)

    assert folders.purge_soft_deleted_folders() == 2
    assert not exists(gone) and not exists(other_gone)
    assert exists(live)


def test_a_deleted_chain_is_purged_from_the_bottom_up_in_one_run_even_with_tiny_batches(org, settings):
    settings.CLEANUP_BATCH_SIZE = 1
    parent = make_folder(org)
    child = make_folder(org, parent)
    grandchild = make_folder(org, child)
    soft_delete(parent, child, grandchild)

    assert folders.purge_soft_deleted_folders() == 3
    assert not Folder.objects.filter(pk__in=[parent.pk, child.pk, grandchild.pk]).exists()


def test_a_deleted_folder_stays_while_a_soft_deleted_document_still_sits_in_it_and_goes_after_the_documents_are_purged(org):
    folder = make_folder(org)
    document = make_document(org, folder, deleted_at=timezone.now() - timedelta(days=2))
    soft_delete(folder)

    assert folders.purge_soft_deleted_folders() == 0
    assert exists(folder)

    assert documents.purge_soft_deleted_documents() == 1  # 문서가 먼저
    assert folders.purge_soft_deleted_folders() == 1  # 그다음 폴더
    assert not exists(folder)
    assert not type(document).objects.filter(pk=document.pk).exists()


def test_the_default_scope_rows_of_a_purged_folder_go_with_it(org):
    department = make_department(org)
    folder = make_folder(org, visibility="DEPARTMENTS")
    FolderDepartment.objects.create(org=org, folder=folder, department=department)
    soft_delete(folder)

    folders.purge_soft_deleted_folders()

    assert not FolderDepartment.objects.filter(folder_id=folder.pk).exists()


def test_a_folder_that_got_a_document_after_the_candidates_were_read_is_not_deleted(org, monkeypatch):
    folder = make_folder(org)
    soft_delete(folder)
    monkeypatch.setattr(occupancy, "folder_ids_with_documents", lambda org_id: set())  # 오래된 목록: 문서가 없다고 한다
    make_document(org, folder)  # 그 뒤에 문서가 들어갔다

    assert folders.purge_soft_deleted_folders() == 0
    assert exists(folder)


def test_a_folder_that_got_a_child_after_the_candidates_were_read_is_not_deleted(org, monkeypatch):
    folder = make_folder(org)
    soft_delete(folder)
    candidates = iter([[folder.pk], []])
    monkeypatch.setattr(services, "_deletable_folder_ids", lambda *args, **kwargs: next(candidates))
    make_folder(org, folder)  # 후보를 읽은 뒤 하위 폴더가 생겼다

    assert folders.purge_soft_deleted_folders() == 0
    assert exists(folder)


def test_a_folder_that_is_live_again_when_the_delete_statement_runs_is_not_deleted(org, monkeypatch):
    folder = make_folder(org)
    soft_delete(make_folder(org))  # 이 조직이 정리 대상에 오르게 한다
    candidates = iter([[folder.pk], []])
    monkeypatch.setattr(services, "_deletable_folder_ids", lambda *args, **kwargs: next(candidates))  # 소프트 삭제가 아닌 폴더가 후보로 온다

    assert folders.purge_soft_deleted_folders() == 0
    assert exists(folder)


def test_a_second_run_changes_nothing(org):
    soft_delete(make_folder(org))

    assert folders.purge_soft_deleted_folders() == 1
    assert folders.purge_soft_deleted_folders() == 0


@pytest.mark.django_db(transaction=True)
def test_a_folder_delete_that_is_still_open_makes_the_purge_wait_for_the_tree_lock_and_then_purge_it():
    org = make_org("폴더 경합")
    earlier = make_folder(org)
    soft_delete(earlier)  # 이미 지운 폴더가 있어 이 조직이 정리 대상에 오른다
    folder = make_folder(org)
    results = []

    def runner():
        try:
            results.append(("ok", folders.purge_soft_deleted_folders()))
        except BaseException as exc:
            results.append(("crash", exc))
        finally:
            connections.close_all()

    with transaction.atomic():
        lock_organization_tree(org.id)  # 폴더 지우기가 조직 트리 잠금을 쥐고 소프트 삭제를 쓰는 중이다(아직 커밋 전)
        soft_delete(folder)
        thread = threading.Thread(target=runner)
        thread.start()
        time.sleep(WAIT)
        assert thread.is_alive(), "정리가 조직 트리 잠금을 기다리지 않았다"
    thread.join(timeout=30)

    assert results == [("ok", 2)]  # 잠금을 기다린 뒤 방금 커밋된 소프트 삭제까지 본다
    assert not exists(folder) and not exists(earlier)


def test_a_batch_whose_candidates_all_lost_their_eligibility_does_not_stop_the_purge(org, settings, monkeypatch):
    import uuid

    settings.CLEANUP_BATCH_SIZE = 1
    eligible = [make_folder(org), make_folder(org)]
    soft_delete(*eligible)
    real = services._deletable_folder_ids
    pages = []

    def stale_first_page(org_id, limit, after=None):
        pages.append(after)
        if after is None:
            return [uuid.UUID(int=0)]  # 읽은 뒤 자격을 잃은(없어진) 후보만 있는 첫 배치
        return real(org_id, limit, after)

    monkeypatch.setattr(services, "_deletable_folder_ids", stale_first_page)

    assert folders.purge_soft_deleted_folders() == 2  # 첫 배치가 0행이어도 뒤의 자격 있는 폴더를 남기지 않는다
    assert not Folder.objects.filter(pk__in=[folder.pk for folder in eligible]).exists()


def test_a_parent_that_becomes_deletable_only_after_its_child_goes_is_purged_in_the_same_run_even_when_its_id_sorts_first(org, settings):
    settings.CLEANUP_BATCH_SIZE = 1
    chain = [make_folder(org)]
    for _ in range(3):
        chain.append(make_folder(org, chain[-1]))
    soft_delete(*chain)

    assert folders.purge_soft_deleted_folders() == 4
