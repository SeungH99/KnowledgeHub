"""편집기의 접근 판정(시스템 아키텍처 5.5, API 명세서 3절 "앱 안 문서 편집", 확장 D33·D63).

편집 경로는 내용을 읽으므로 읽을 때마다 "관리 범위 AND 열람 ACL"이다. 관리 범위와 저장 전 문서의 이름 노출은 `library.documents.access`가,
열람 ACL은 `search.editable_documents` 한 곳이 판정한다. 하나라도 실패하면 없는 문서와 같은 404다.
저장 전(DRAFT) 문서의 편집은 `ORG_ALL`이어도 만든 사람만 한다(확장 D63. 남의 것은 이름만 보고 버릴 수 있다).

404를 먼저 가리고 상태 판정(409)은 그 뒤에 한다. 상태 응답으로 열람할 수 없는 문서의 존재를 드러내지 않으려는 순서다.
"""

from rest_framework.exceptions import NotFound

from config.api_exceptions import ProblemError
from library.documents import access
from library.documents.models import Lifecycle
from library.editing import capabilities
from library.formats import registry
from search.api import editable_documents
from search.scope import AccessScope


def get_editable_document(authority, document_id, *, lock=False):
    """편집기가 이 사람에게 보여 줄 수 있는 문서 하나. lock이면 Document 행을 FOR UPDATE로 잠근다(잠금 순서 4번).

    잠근 뒤에 열람 ACL을 읽으므로 잠금을 얻은 시점의 철회가 반영된다.
    """
    document = access.get_visible_document(authority, document_id, lock=lock)
    if document.lifecycle == Lifecycle.DRAFT and document.created_by_user_id != authority.user_id:
        raise NotFound()
    if document.lifecycle == Lifecycle.UPLOAD_PENDING:
        # 파일 대기 문서의 이름과 상태는 만든 사람과 ORG_ALL만 이미 본다(확장 D63). 내용이 없으니 편집할 것이 없다.
        raise ProblemError("DOCUMENT_STATE_CONFLICT")
    scope = AccessScope(org_id=authority.org_id, user_id=authority.user_id)
    if not editable_documents(scope, ids=[document.id]).exists():
        raise NotFound()
    return document


def require_editable_state(document):
    """편집을 시작할 수 있는 문서인가: 저장 전 또는 READY이고 이 배포가 편집기를 구현한 형식. 아니면 409 DOCUMENT_STATE_CONFLICT.

    업로드 PDF(UPLOAD_ONLY)와 파일 대기 문서, 이 배포에 꺼진 형식, 아직 편집기가 없는 형식이 걸린다.
    """
    if document.lifecycle not in (Lifecycle.DRAFT, Lifecycle.READY):
        raise ProblemError("DOCUMENT_STATE_CONFLICT")
    if not capabilities.is_editable_format(document.format):
        raise ProblemError("DOCUMENT_STATE_CONFLICT")
    return registry.ALL_FORMATS[document.format]
