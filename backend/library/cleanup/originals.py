"""고아 원문 정리(시스템 아키텍처 8.1 (5), 5.2, 확장 설계 T25). 참조하는 `DocumentVersion`이 없는 원본·정화 HTML 파일만 지운다.

원본은 내용 주소(`org/{org}/sha256/{sha256}`)라 같은 내용의 버전이 한 파일을 함께 가리킨다. 그래서 문서를 지우거나 접수가 실패한 뒤 남은 파일은
이 정리가 한 곳에서 모아 지운다(문서의 물리 정리는 파일을 건드리지 않는다). 정화 HTML(`org/{org}/html/{version}/{job}.html`)은 색인 작업이 쓰고 활성 전환이
버전 행에 연결하므로, 실패하거나 목표에서 밀린 작업이 남긴 파일도 여기서 지운다. `tmp/`의 오래된 파일은 쓰다 죽은 프로세스의 임시 파일이다.

안전 규칙(파일마다): 같은 키의 접수·정리를 줄 세우는 `storage.lock_original` 아래에서 (1) 파일 나이가 `CLEANUP_ORPHAN_ORIGINAL_MIN_AGE_HOURS` 이상이고
(2) `storage_key` 또는 `html_storage_key`로 이 키를 가리키는 버전이 어느 조직에도 없음을 다시 확인한 뒤에만 지운다.
참조 키 집합은 걷기 전에 한 번 읽고(파일마다 `DocumentVersion`을 순차 스캔하지 않으려는 것이다) 거기 없는 파일, 곧 고아로 보이는 파일만 잠금 아래에서 DB로 다시 확인한다.
집합을 읽은 뒤 새로 참조된 파일은 이 재확인이 살리고, 집합에 있다가 그 사이 참조를 잃은 파일은 다음 실행이 지운다. 나이 기준은 파일을 쓴 뒤 행이 커밋되기 전의 파일
(색인 작업의 HTML, 접수 도중의 원본)을 지우지 않으려는 것이다. 접수 트랜잭션은 `pin`으로 같은 잠금을 잡고 파일이 없으면 다시 쓰므로 정리가 먼저 지워도 접수는 깨지지 않는다.
"""

import logging
import os
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from config.cleanup import Tally
from library.documents import storage
from library.documents.models import DocumentVersion

logger = logging.getLogger("kh.cleanup")

_TMP = "tmp"


def _old_files(cutoff):
    """저장소 안의 오래된 파일의 키를 하나씩 내보낸다. `org/` 아래 파일과 `tmp/` 아래 파일만 본다."""
    root = settings.ORIGINAL_STORAGE_ROOT
    for top in ("org", _TMP):
        for directory, _, names in os.walk(os.path.join(root, top)):
            for name in names:
                path = os.path.join(directory, name)
                try:
                    if os.path.getmtime(path) < cutoff.timestamp():
                        yield os.path.relpath(path, root).replace(os.sep, "/")
                except FileNotFoundError:
                    continue


def _is_old(key, cutoff):
    try:
        return os.path.getmtime(storage.local_path(key)) < cutoff.timestamp()
    except FileNotFoundError:
        return False


def _purge_one(key, cutoff):
    """파일 하나를 잠그고 다시 확인한 뒤 지운다. 지웠으면 True."""
    if key.startswith(_TMP + "/"):
        if not _is_old(key, cutoff):
            return False
        storage.delete(key)
        return True
    with transaction.atomic():
        storage.lock_original(key)
        if not _is_old(key, cutoff):
            return False  # 그 사이 사라졌거나 접수가 다시 썼다
        if DocumentVersion.objects.filter(Q(storage_key=key) | Q(html_storage_key=key)).exists():
            return False
        storage.delete(key)
        return True


def _referenced_keys():
    """어느 조직의 버전이든 가리키는 원본·정화 HTML 키의 집합. 한 번 읽는다."""
    keys = set()
    for storage_key, html_storage_key in DocumentVersion.objects.values_list("storage_key", "html_storage_key").iterator():
        keys.add(storage_key)
        if html_storage_key:
            keys.add(html_storage_key)
    return keys


def purge_orphan_originals(*, now=None):
    """참조 없는 오래된 파일을 지우고 지운 파일 수를 돌려준다. 파일 하나의 오류는 그 파일만 건너뛰고 세어 둔다."""
    cutoff = (now or timezone.now()) - timedelta(hours=settings.CLEANUP_ORPHAN_ORIGINAL_MIN_AGE_HOURS)
    referenced = _referenced_keys()
    tally = Tally(logger)
    for key in _old_files(cutoff):
        if key in referenced:
            continue
        with tally.item(f"original {key}", also=(OSError,)):
            tally.deleted += _purge_one(key, cutoff)
    return tally.count()
