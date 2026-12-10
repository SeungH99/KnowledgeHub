"""문서의 관리 범위와 이름 노출(API 명세서 3절, 시스템 아키텍처 3.1·3.3, 확장 D33·D63).

관리 범위(AdminScope) 안 문서만 ADMIN에게 보인다. `ORG_ALL`은 조직의 모든 문서이고 `DEPARTMENT`는 그 부서(들)에만 열람이 제한된
문서(`visibility = DEPARTMENTS`이고 열람 부서가 모두 자기 부서 안)다. 이름 바꾸기·옮기기·지우기·새 버전 올리기는 내용을 읽지 않으므로
관리 범위만 보고(확장 D33), 편집기·뷰어·원문처럼 내용을 읽는 동작의 "AND 열람 ACL"은 `search.allowed_documents`(이슈 7)가 더한다.

저장 전(DRAFT)·파일 대기(UPLOAD_PENDING) 문서의 이름과 상태는 만든 사람과 `ORG_ALL`만 본다(확장 D63). 범위 밖이거나 이 규칙에 걸러진
문서는 없는 문서와 같은 404다.
"""

from django.db.models import Exists, OuterRef, Q
from rest_framework.exceptions import NotFound

from library.documents.models import Document, DocumentDepartment, Lifecycle
from library.folders.models import Visibility


def managed_documents(authority):
    """관리 범위 안의, 지우지 않은 문서."""
    queryset = Document.objects.filter(org_id=authority.org_id, deleted_at__isnull=True)
    if authority.org_all:
        return queryset
    if not authority.department_ids:
        return queryset.none()
    departments = DocumentDepartment.objects.filter(org_id=authority.org_id, document_id=OuterRef("pk"))
    outside = departments.exclude(department_id__in=authority.department_ids)
    return queryset.filter(visibility=Visibility.DEPARTMENTS).filter(Exists(departments)).filter(~Exists(outside))


def visible_documents(authority):
    """이 ADMIN이 이름과 상태를 볼 수 있는 문서: 관리 범위 안이고, 저장 전·파일 대기는 만든 사람과 ORG_ALL만."""
    queryset = managed_documents(authority)
    if authority.org_all:
        return queryset
    return queryset.filter(Q(lifecycle=Lifecycle.READY) | Q(created_by_user_id=authority.user_id))


def get_visible_document(authority, document_id, lock=False):
    """보이는 문서 하나. 없거나 범위 밖이거나 이름이 가려진 문서는 모두 같은 404다. lock이면 행을 FOR UPDATE로 잠근다."""
    queryset = visible_documents(authority)
    if lock:
        queryset = queryset.select_for_update()
    document = queryset.filter(id=document_id).first()
    if document is None:
        raise NotFound()
    return document
