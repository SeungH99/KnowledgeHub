"""편집 API(API 명세서 3절 "앱 안 문서 편집"). 모두 ADMIN이고 쓰기는 Idempotency-Key가 필수다.

역할 판정은 요청마다 AdminScope로 다시 계산해 멱등 재생 앞에서 한다(API 명세서 8절 3항). 문서 단위 판정(관리 범위 AND 열람 ACL)은
서비스가 한다(library/editing/access.py).
"""

from library.documents.views import DocumentApiView
from idempotency.service import read_idempotency_key, run_idempotent
from library.editing import services
from library.folders import services as folder_services


class EditLease(DocumentApiView):
    """POST documents/{id}/edit-lease/: 편집 시작. 남이 편집 중이면 오류가 아니라 읽기 전용(read_only)으로 연다."""

    def post(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)

        def work():
            return 200, services.start_editing(authority, document_id)

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="documents.edit_lease",
            target_key=str(document_id),
            canonical={},
            work=work,
        )
