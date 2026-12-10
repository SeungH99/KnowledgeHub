"""쌍별 설명 함수(KH-F09). 집합 SQL(`search/acl.py`)과 의도적으로 따로 구현한다(기능정의서 KH-F09, 시스템 아키텍처 2절 "OV11 합의").

행을 하나씩 읽어 사유 4개(MEMBERSHIP, DEPARTMENT, DELETED, ACTIVE_VERSION)를 계산한다. 저장 전·파일 대기·활성 색인이 없는 READY는 모두
ACTIVE_VERSION 사유다(ERD 5절). 집합 SQL과 같은 허용·거절을 내는지는 tests/test_search_equivalence.py가 시드 전 조합으로 확인한다.
"""

from dataclasses import dataclass

from library.documents.models import Document, DocumentDepartment, Lifecycle
from library.folders.models import Folder, Visibility
from organizations.models import DepartmentMembership, Membership

MEMBERSHIP = "MEMBERSHIP"
DEPARTMENT = "DEPARTMENT"
DELETED = "DELETED"
ACTIVE_VERSION = "ACTIVE_VERSION"
REASON_CODES = (MEMBERSHIP, DEPARTMENT, DELETED, ACTIVE_VERSION)


@dataclass(frozen=True)
class Explanation:
    allowed: bool
    reasons: tuple  # ((code, passed), ...) REASON_CODES 순서


def _in_folder(document, folder_id):
    folder = Folder.objects.filter(org_id=document.org_id, id=folder_id).first()
    if folder is None:
        return False
    own = Folder.objects.get(org_id=document.org_id, id=document.folder_id)
    return own.path == folder.path or own.path.startswith(folder.path + ".")


def explain_access(scope, document_id):
    document = Document.objects.get(pk=document_id)
    has_membership = Membership.objects.filter(org_id=document.org_id, user_id=scope.user_id, revoked_at__isnull=True).exists()
    if document.visibility == Visibility.ORG:
        department_ok = True
    else:
        listed = DocumentDepartment.objects.filter(document_id=document.id).values_list("department_id", flat=True)
        department_ok = DepartmentMembership.objects.filter(
            org_id=document.org_id, user_id=scope.user_id, department_id__in=list(listed)
        ).exists()
    not_deleted = document.deleted_at is None
    has_active = document.lifecycle == Lifecycle.READY and document.active_index_job_id is not None and document.active_version_id is not None
    reasons = (
        (MEMBERSHIP, has_membership),
        (DEPARTMENT, department_ok),
        (DELETED, not_deleted),
        (ACTIVE_VERSION, has_active),
    )
    allowed = all(passed for _, passed in reasons) and document.org_id == scope.org_id
    if allowed and scope.folder_id is not None:
        allowed = _in_folder(document, scope.folder_id)
    return Explanation(allowed=allowed, reasons=reasons)
