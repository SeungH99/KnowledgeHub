"""원본 저장소: 로컬 볼륨의 내용 주소 파일(시스템 아키텍처 5.2, 리뷰어 A-9). 키는 org/{org_id}/sha256/{sha256}이고 확장자는 고정하지 않는다."""

import hashlib
import os
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from library.documents import storage

ORG_ID = uuid.uuid4()
OTHER_ORG_ID = uuid.uuid4()


def upload(content="%PDF-1.4 가상 원본".encode(), name="가상.pdf"):
    return SimpleUploadedFile(name, content)


def test_the_key_is_org_scoped_and_content_addressed():
    sha = hashlib.sha256(b"abc").hexdigest()

    assert storage.storage_key(ORG_ID, sha) == f"org/{ORG_ID}/sha256/{sha}"


def test_store_writes_the_bytes_under_the_content_address(settings):
    content = "%PDF-1.4 가상 원본".encode()

    stored = storage.store(ORG_ID, upload(content))

    assert stored.sha256 == hashlib.sha256(content).hexdigest()
    assert stored.byte_size == len(content)
    assert stored.key == f"org/{ORG_ID}/sha256/{stored.sha256}"
    assert stored.created is True
    with storage.open_original(stored.key) as handle:
        assert handle.read() == content
    assert os.path.isfile(os.path.join(settings.ORIGINAL_STORAGE_ROOT, "org", str(ORG_ID), "sha256", stored.sha256))


def test_storing_the_same_content_twice_keeps_one_file(settings):
    first = storage.store(ORG_ID, upload())
    second = storage.store(ORG_ID, upload(name="다른 이름.pdf"))

    assert second.key == first.key
    assert (first.created, second.created) == (True, False)
    directory = os.path.join(settings.ORIGINAL_STORAGE_ROOT, "org", str(ORG_ID), "sha256")
    assert os.listdir(directory) == [first.sha256]


def test_the_same_content_in_two_organizations_is_stored_separately():
    first = storage.store(ORG_ID, upload())
    second = storage.store(OTHER_ORG_ID, upload())

    assert first.key != second.key
    assert storage.exists(first.key) and storage.exists(second.key)


def test_no_temporary_file_is_left_behind(settings):
    storage.store(ORG_ID, upload())
    storage.store(ORG_ID, upload())

    tmp_dir = os.path.join(settings.ORIGINAL_STORAGE_ROOT, "tmp")
    assert not os.path.isdir(tmp_dir) or os.listdir(tmp_dir) == []


class BrokenUpload:
    """읽다가 끊기는 업로드."""

    def chunks(self):
        yield b"%PDF-1.4 "
        raise OSError("연결이 끊겼습니다")


def test_a_failed_read_leaves_neither_a_stored_file_nor_a_temporary_file(settings):
    with pytest.raises(OSError):
        storage.store(ORG_ID, BrokenUpload())

    root = settings.ORIGINAL_STORAGE_ROOT
    leftovers = [name for _, _, files in os.walk(root) for name in files]
    assert leftovers == []


def test_delete_removes_the_file_and_ignores_a_missing_one():
    stored = storage.store(ORG_ID, upload())

    storage.delete(stored.key)
    storage.delete(stored.key)

    assert not storage.exists(stored.key)


def test_a_key_that_escapes_the_root_is_refused():
    with pytest.raises(Exception):
        storage.exists("../../etc/passwd")


# --- 원본 쓰기(트랜잭션 밖)와 접수 트랜잭션의 만남: 같은 내용의 요청이 서로의 원본을 지우지 않게 한다 ---


@pytest.mark.django_db
def test_pin_restores_an_original_that_a_failed_request_deleted():
    first = upload()
    stored = storage.store(ORG_ID, first)
    storage.delete(stored.key)  # 같은 내용을 먼저 쓴 다른 요청이 실패해 지웠다

    from django.db import transaction

    with transaction.atomic():
        pinned = storage.pin(ORG_ID, stored, upload())

    assert storage.exists(stored.key)
    assert pinned.created is True  # 이 요청이 다시 썼으니 접수가 실패하면 이 요청이 지워야 한다
    with storage.open_original(stored.key) as handle:
        assert hashlib.sha256(handle.read()).hexdigest() == stored.sha256


@pytest.mark.django_db(transaction=True)
def test_cleanup_waits_for_an_intake_that_pins_the_same_original_and_then_keeps_it():
    import threading
    import time

    from django.db import connections, transaction

    from library.documents import services
    from library.documents.models import DocumentVersion
    from tests.document_helpers import make_document, make_member_user
    from tests.factories import make_org

    org = make_org("원본 경합")
    user = make_member_user(org)
    document = make_document(org, user=user)
    writer = storage.store(org.id, upload())  # 요청 A: 원본을 새로 썼고 접수가 실패해 정리하려 한다
    reader = storage.store(org.id, upload())  # 요청 B: 같은 내용이라 이미 있는 파일을 가리킨다
    assert (writer.created, reader.created) == (True, False)
    cleaned = []

    def cleanup():
        try:
            services.discard_unreferenced_original(org.id, writer)
            cleaned.append("done")
        finally:
            connections.close_all()

    with transaction.atomic():
        storage.pin(org.id, reader, upload())  # B의 접수 트랜잭션이 원본을 쥐었다(아직 커밋 전)
        thread = threading.Thread(target=cleanup)
        thread.start()
        time.sleep(0.6)
        assert thread.is_alive(), "정리가 접수 트랜잭션의 원본 잠금을 기다리지 않았다"
        DocumentVersion.objects.create(
            org=org, document=document, version_no=1, format="pdf", source="UPLOAD", status="VALIDATED",
            storage_key=reader.key, sha256=reader.sha256, byte_size=reader.byte_size, uploaded_by_user=user,
        )
    thread.join(timeout=30)

    assert cleaned == ["done"]
    assert storage.exists(reader.key)  # 버전이 가리키는 원본은 정리가 지우지 않는다


@pytest.mark.django_db
def test_pin_keeps_created_as_is_when_the_file_is_still_there():
    from django.db import transaction

    reader = storage.store(ORG_ID, upload())
    again = storage.store(ORG_ID, upload())  # created False

    with transaction.atomic():
        pinned = storage.pin(ORG_ID, again, upload())

    assert pinned == again and pinned.created is False
    assert reader.key == pinned.key


# --- 색인 워커가 쓰는 두 함수(이슈 6): 파싱 자식 프로세스에 줄 로컬 경로, 버전별 정화 HTML 쓰기 ---


def test_local_path_points_at_the_stored_file(settings):
    stored = storage.store(ORG_ID, upload(b"abc"))

    path = storage.local_path(stored.key)

    assert path == os.path.join(settings.ORIGINAL_STORAGE_ROOT, "org", str(ORG_ID), "sha256", stored.sha256)
    assert open(path, "rb").read() == b"abc"


def test_local_path_refuses_a_key_that_leaves_the_storage_root():
    with pytest.raises(Exception, match="outside|base path"):
        storage.local_path("../../etc/passwd")


def test_put_bytes_writes_a_file_readable_by_key_and_replaces_whole(settings):
    key = f"org/{ORG_ID}/html/version/job.html"

    storage.put_bytes(key, "<p>첫</p>".encode())
    storage.put_bytes(key, "<p>둘째</p>".encode())

    with storage.open_original(key) as handle:
        assert handle.read() == "<p>둘째</p>".encode()
    assert os.listdir(os.path.join(settings.ORIGINAL_STORAGE_ROOT, "tmp")) == []
