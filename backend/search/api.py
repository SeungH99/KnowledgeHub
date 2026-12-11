"""`search` 공개 함수(시스템 아키텍처 2절 표). 모든 ACL 판정은 `search.acl`의 집합 SQL 한 곳을 지난다."""

from django.db.models.expressions import RawSQL

from library.documents.models import Chunk, Document
from library.folders.models import Folder
from search import acl, explain, hybrid


def allowed_documents(scope, ids=None):
    """사용자가 열람할 수 있는 문서(활성 READY 버전이 있고 지우지 않음)의 QuerySet. ids가 있으면 그 안으로 좁힌다.

    뷰어와 내용을 읽는 동작의 단일 판정이다(확장 D33, D57). 호출하는 쪽은 이 QuerySet을 더 거르고 정렬해도 된다.
    """
    sql, params = acl.documents_sql(scope, ids)
    return Document.objects.filter(id__in=RawSQL(sql, params))


def editable_documents(scope, ids=None):
    """편집기가 열 수 있는 문서의 QuerySet(열람 ACL 조건 1·2·4). 저장 전 문서와 아직 색인되지 않은 READY 문서를 포함한다.

    `allowed_documents`와 같은 SQL 한 곳이고 활성 색인 요구만 뺐다. 관리 범위와 저장 전 문서의 만든 사람 확인은 호출하는 쪽(library 편집 서비스)이 더한다.
    """
    sql, params = acl.documents_sql(scope, ids, editable=True)
    return Document.objects.filter(id__in=RawSQL(sql, params))


def allowed_chunks(scope, ids):
    """ids 중 사용자가 열람할 수 있고 활성 색인에 속한 청크의 QuerySet."""
    sql, params = acl.chunks_sql(scope, ids)
    return Chunk.objects.filter(id__in=RawSQL(sql, params))


def visible_folders(scope):
    """사용자에게 보이는 폴더의 QuerySet. 관리자는 지우지 않은 모든 폴더, 그 밖은 열람할 수 있는 문서가 하위에 있는 폴더다.

    트리, 폴더 고르기, 폴더 범위 질문의 빈 범위 판정, 다시 연 대화의 범위 이름 판정이 같이 쓴다(확장 D56).
    """
    sql, params = acl.folders_sql(scope)
    return Folder.objects.filter(id__in=RawSQL(sql, params))


def explain_access(scope, document_id):
    """scope.user_id 사용자가 문서를 열람할 수 있는지와 사유(KH-F09). 집합 SQL을 쓰지 않고 행을 하나씩 읽는다."""
    return explain.explain_access(scope, document_id)


def candidates(scope, query, **options):
    """질의의 후보 청크(키워드 + 벡터 + RRF). 둘 다 ACL을 순위 전에 적용한다. 임베딩 실패·시간 초과는 503 SEARCH_UNAVAILABLE."""
    return hybrid.candidates(scope, query, **options)
