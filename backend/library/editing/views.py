"""편집 API(API 명세서 3절 "앱 안 문서 편집"). 모두 ADMIN이고 쓰기는 Idempotency-Key가 필수다.

역할 판정은 요청마다 AdminScope로 다시 계산해 멱등 재생 앞에서 한다(API 명세서 8절 3항). 문서 단위 판정(관리 범위 AND 열람 ACL)은
서비스가 한다(library/editing/access.py).
"""

from rest_framework.response import Response

from config.problems import problem_body
from config.timeformat import iso
from idempotency.service import read_idempotency_key, run_idempotent
from library.documents.views import DocumentApiView, accepted_body, run_with_stored_original
from library.editing import services
from library.editing.models import DraftKind
from library.editing.serializers import ConflictCopySerializer, PutDraftSerializer, SaveSerializer, draft_body
from library.folders import services as folder_services
from library.folders.serializers import scope_json, scope_of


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


class Draft(DocumentApiView):
    """GET documents/{id}/draft/: 내 임시 저장 읽기. PUT: 자동 저장(draft_id·base_version_id 대조, 토큰이 같을 때만 임대 연장)."""

    def get(self, request, org_id, document_id):
        authority = self.authority()
        folder_services.require_manage(authority)
        return Response(draft_body(services.read_draft(authority, self.path_id(document_id))))

    def put(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        serializer = PutDraftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        def work():
            draft, expires_at = services.autosave(authority, document_id, **data)
            if expires_at is None:
                # 임시 저장은 쓴 그대로 남기고 임대 연장만 실패했다. 예외로 올리면 쓰기까지 되돌려지므로 409 본문을 직접 돌려준다.
                return problem_body(request, "EDIT_LEASE_LOST")
            return 200, {"updated_at": iso(draft.updated_at), "lease": {"expires_at": iso(expires_at)}}

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="documents.draft_put",
            target_key=str(document_id),
            canonical={
                "draft_id": str(data["draft_id"]),
                "base_version_id": str(data["base_version_id"]) if data["base_version_id"] else None,
                "lease_token": str(data["lease_token"]),
                "schema_version": data["schema_version"],
                "content": data["content"],
            },
            work=work,
        )


class ConflictCopyRead(DocumentApiView):
    """GET documents/{id}/conflict-copy/: 내 충돌 사본 읽기(없으면 404)."""

    def get(self, request, org_id, document_id):
        authority = self.authority()
        folder_services.require_manage(authority)
        return Response(draft_body(services.read_draft(authority, self.path_id(document_id), DraftKind.CONFLICT_COPY)))


class Save(DocumentApiView):
    """POST documents/{id}/save/: [저장]. 202 새 버전과 색인 작업. 원본 파일은 접수가 통과한 뒤에만 쓰고, 거절되면 이 요청이 새로 쓴 파일을 지운다."""

    def post(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        serializer = SaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        scope = scope_of(data["scope"]) if "scope" in data else None
        holder = {"stored": None}

        def written(stored):
            holder["stored"] = stored

        def work():
            accepted, new_draft_id = services.save(
                authority, document_id, draft_id=data["draft_id"], lease_token=data["lease_token"], scope=scope, written=written
            )
            return 202, {
                **accepted_body(accepted),
                "draft": {"id": str(new_draft_id), "base_version_id": str(accepted.version.id)},
            }

        return run_with_stored_original(
            request,
            membership=self.membership,
            holder=holder,
            key=key,
            operation="documents.save",
            target_key=str(document_id),
            canonical={
                "draft_id": str(data["draft_id"]),
                "lease_token": str(data["lease_token"]),
                "scope": scope_json(scope) if scope else None,
            },
            work=work,
        )


class ConflictCopy(DocumentApiView):
    """POST documents/{id}/draft/conflict-copy/: [내 내용 복사하고 최신 버전 열기]. 이전 사본은 replace_existing으로 덮기를 확인한 요청에서만 덮는다."""

    def post(self, request, org_id, document_id):
        document_id = self.path_id(document_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        serializer = ConflictCopySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        def work():
            return 200, services.convert_to_conflict_copy(
                authority, document_id, draft_id=data["draft_id"], replace_existing=data["replace_existing"]
            )

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="documents.conflict_copy",
            target_key=str(document_id),
            canonical={"draft_id": str(data["draft_id"]), "replace_existing": data["replace_existing"]},
            work=work,
        )
