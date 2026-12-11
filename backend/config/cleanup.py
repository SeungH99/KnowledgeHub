"""매일 정리 단계가 함께 쓰는 도우미(시스템 아키텍처 8.1, 이슈 11).

- `Count`: 단계가 돌려주는 지운 개수. int처럼 쓰고, 항목 하나가 DB 오류로 실패해 건너뛴 수를 `failed`에 담는다. 단계는 항목마다 실패를 가두어 같은 행 하나가
  고정된 순서의 단계 전체를 매일 막지 않게 하지만, 가둔 실패는 조용히 사라지지 않는다. 실행기(`answers/daily_cleanup.py`)가 `failed`가 있으면 그 단계를 실패로 보고한다.
- `Tally`: 항목마다 `with tally.item(...)`으로 감싸 DB 오류(`DatabaseError`: 무결성 위반, 교착, 잠금 시간 초과)를 로그에 남기고 세어 두고 다음 항목으로 간다.
  호출하는 쪽은 `with tally.item(...)` 안에서 `transaction.atomic()`을 열어야 오류 때 그 항목의 변경만 되돌아간다.
- `keyset`: 후보를 `(정렬 시각, id)` 키셋으로 `CLEANUP_BATCH_SIZE`개씩 읽는다. 이미 본 행을 배열로 넘기지 않아 후보 수에 선형이고, 지우지 못해 남은 행에서 맴돌지 않는다.
"""

from contextlib import contextmanager

from django.conf import settings
from django.db import DatabaseError


class Count(int):
    def __new__(cls, deleted, failed=0):
        count = super().__new__(cls, deleted)
        count.failed = failed
        return count


class Tally:
    def __init__(self, logger):
        self.logger = logger
        self.deleted = 0
        self.failed = 0

    @contextmanager
    def item(self, label, also=()):
        """`also`는 DB 오류 말고 같은 방식으로 가둘 예외(파일 시스템 오류 같은 것)다."""
        try:
            yield
        except (DatabaseError, *also):
            self.logger.exception("cleanup item failed: %s", label)
            self.failed += 1

    def count(self):
        return Count(self.deleted, self.failed)


def keyset(select):
    """`select(after, limit)`가 돌려주는 행 `(id, ..., 정렬 시각)`을 하나씩 내보낸다. `after`는 None이거나 직전 배치 마지막 행의 `(정렬 시각, id)`다."""
    limit = settings.CLEANUP_BATCH_SIZE
    after = None
    while True:
        rows = select(after, limit)
        yield from rows
        if len(rows) < limit:
            return
        after = (rows[-1][-1], rows[-1][0])


def after_clause(after, timestamp_column, id_column):
    """키셋 조건의 SQL 조각과 매개변수. 첫 페이지(after가 None)면 비어 있다."""
    if after is None:
        return "", {}
    return f"AND ({timestamp_column}, {id_column}) > (%(after_ts)s, %(after_id)s)", {"after_ts": after[0], "after_id": after[1]}
