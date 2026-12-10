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
