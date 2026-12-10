"""업로드 원본의 비공개 저장소(시스템 아키텍처 5.2, 리뷰어 A-9). 로컬 볼륨의 내용 주소 파일이고 외부 저장 서비스는 쓰지 않는다.

키는 `org/{org_id}/sha256/{sha256}`이다. 확장자를 고정하지 않고 형식은 `DocumentVersion.format`이 가진다. 같은 조직 안에서 같은 내용은
같은 파일을 가리키므로 같은 키 재전송과 중복 업로드가 파일을 늘리지 않는다. 조직마다 따로 두어 한 조직의 파일 삭제가 다른 조직에 닿지 않는다.

원본 쓰기는 DB 트랜잭션 밖이다. 임시 파일에 쓰며 sha256을 계산한 뒤 `os.replace`로 제자리에 옮기므로 읽는 쪽이 덜 쓴 파일을 보지 못한다.
경로 해석은 `FileSystemStorage.path()`(safe_join)가 맡아 루트 밖으로 나가는 키를 거절한다.

같은 조직의 같은 내용은 같은 파일이라서, 접수가 실패해 원본을 지우려는 요청과 같은 파일을 가리키며 접수하는 요청이 겹칠 수 있다.
둘은 키마다 트랜잭션 advisory lock(`lock_original`)으로 줄을 선다: 접수 트랜잭션은 `pin`으로 잠그고 파일이 없으면 다시 쓰며, 정리는 같은 잠금
아래에서 참조가 없을 때만 지운다. 접수 트랜잭션이 커밋(잠금 해제)하기 전에는 정리가 참조를 볼 수 없으므로 기다린다.
"""

import hashlib
import os
import uuid
from dataclasses import dataclass

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import connection

_TMP_DIR = "tmp"


@dataclass(frozen=True)
class StoredFile:
    key: str
    sha256: str
    byte_size: int
    created: bool  # 이 호출이 파일을 새로 만들었으면 True, 같은 내용이 이미 있었으면 False


def _storage():
    return FileSystemStorage(location=settings.ORIGINAL_STORAGE_ROOT)


def storage_key(org_id, sha256):
    return f"org/{org_id}/sha256/{sha256}"


def store(org_id, uploaded):
    """업로드(`.chunks()`를 가진 객체)를 내용 주소로 저장한다. 읽다가 실패하면 임시 파일까지 치운다."""
    backend = _storage()
    temp_path = backend.path(f"{_TMP_DIR}/{uuid.uuid4().hex}")
    os.makedirs(os.path.dirname(temp_path), exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    try:
        with open(temp_path, "wb") as handle:
            for chunk in uploaded.chunks():
                digest.update(chunk)
                size += len(chunk)
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
        sha256 = digest.hexdigest()
        key = storage_key(org_id, sha256)
        final_path = backend.path(key)
        if os.path.exists(final_path):
            return StoredFile(key=key, sha256=sha256, byte_size=size, created=False)
        os.makedirs(os.path.dirname(final_path), exist_ok=True)
        os.replace(temp_path, final_path)
        return StoredFile(key=key, sha256=sha256, byte_size=size, created=True)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def exists(key):
    return _storage().exists(key)


def open_original(key):
    return _storage().open(key, "rb")


def delete(key):
    """파일을 지운다. 없으면 아무 일도 하지 않는다."""
    _storage().delete(key)


def lock_original(key):
    """원본 하나의 쓰기·정리를 줄 세우는 트랜잭션 advisory lock. 트랜잭션이 끝나면 풀린다. 트랜잭션 안에서만 부른다."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"kh:original:{key}"])


def pin(org_id, stored, uploaded):
    """접수 트랜잭션 안에서 원본을 잠그고, 그 사이 다른 요청의 정리가 지웠으면 같은 내용을 다시 쓴다.

    돌려주는 StoredFile은 이 요청이 파일을 다시 썼으면 created=True다. 그 요청은 접수가 실패할 때 자기가 쓴 파일을 지워야 한다.
    """
    lock_original(stored.key)
    if exists(stored.key):
        return stored
    rewritten = store(org_id, uploaded)
    return StoredFile(key=rewritten.key, sha256=rewritten.sha256, byte_size=rewritten.byte_size, created=True)


def local_path(key):
    """저장 키의 로컬 파일 경로. 색인 워커가 파싱 자식 프로세스에 파일 이름을 줄 때 쓴다(safe_join이 루트 밖 키를 거절한다)."""
    return _storage().path(key)


def put_bytes(key, data):
    """키 자리에 바이트를 통째로 쓴다(이미 있으면 바꾼다). 임시 파일에 쓰고 os.replace로 옮겨 읽는 쪽이 덜 쓴 파일을 보지 못한다."""
    backend = _storage()
    final_path = backend.path(key)
    temp_path = backend.path(f"{_TMP_DIR}/{uuid.uuid4().hex}")
    os.makedirs(os.path.dirname(temp_path), exist_ok=True)
    os.makedirs(os.path.dirname(final_path), exist_ok=True)
    try:
        with open(temp_path, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, final_path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
