"""`search` 공개 함수(시스템 아키텍처 2절 표). 모든 ACL 판정은 `search.acl`의 집합 SQL 한 곳을 지난다."""

from django.db.models.expressions import RawSQL

from library.documents.models import Chunk, Document
from search import acl


def allowed_documents(scope, ids=None):
    """사용자가 열람할 수 있는 문서(활성 READY 버전이 있고 지우지 않음)의 QuerySet. ids가 있으면 그 안으로 좁힌다.

    뷰어와 내용을 읽는 동작의 단일 판정이다(확장 D33, D57). 호출하는 쪽은 이 QuerySet을 더 거르고 정렬해도 된다.
    """
    sql, params = acl.documents_sql(scope, ids)
    return Document.objects.filter(id__in=RawSQL(sql, params))


def allowed_chunks(scope, ids):
    """ids 중 사용자가 열람할 수 있고 활성 색인에 속한 청크의 QuerySet."""
    sql, params = acl.chunks_sql(scope, ids)
    return Chunk.objects.filter(id__in=RawSQL(sql, params))
