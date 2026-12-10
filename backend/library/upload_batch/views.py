"""묶음 API(API 명세서 3절). 쓰기는 ADMIN이고 Idempotency-Key가 필수다. 역할 판정은 요청마다 AdminScope로 다시 계산해 멱등 재생 앞에서 한다."""

from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from config.query_params import parse_uuid

from idempotency.service import read_idempotency_key, run_idempotent
from library.folders import services as folder_services
from library.folders.authority import admin_authority
from library.folders.serializers import scope_json, scope_of
from library.upload_batch import services
from library.upload_batch.serializers import CreateUploadBatchSerializer, created_body, summary_body
from organizations.access import OrganizationScopedMixin
from organizations.models import Role


class UploadBatchApiView(OrganizationScopedMixin, APIView):
    allowed_roles = (Role.ADMIN,)

    def authority(self):
        return admin_authority(self.membership)


class UploadBatchCollection(UploadBatchApiView):
    def post(self, request, org_id):
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)
        serializer = CreateUploadBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        scope = scope_of(data["scope"])
        items = [{"relative_path": item["relative_path"], "size": item["size"]} for item in data["items"]]

        def work():
            created = services.create_upload_batch(authority, data["target_folder_id"], scope, items)
            return 201, created_body(created)

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="upload_batches.create",
            target_key="collection",
            canonical={"target_folder_id": str(data["target_folder_id"]), "scope": scope_json(scope), "items": items},
            work=work,
        )


def path_batch_id(raw):
    """경로의 묶음 ID. 형식이 틀리면 없는 묶음과 같은 404다."""
    parsed = parse_uuid(raw)
    if parsed is None:
        raise NotFound()
    return parsed


class UploadBatchDetail(UploadBatchApiView):
    def get(self, request, org_id, batch_id):
        authority = self.authority()
        batch = services.get_batch(authority, path_batch_id(batch_id))
        return Response(summary_body(batch, authority))


class UploadBatchCancel(UploadBatchApiView):
    def post(self, request, org_id, batch_id):
        batch_id = path_batch_id(batch_id)
        authority = self.authority()
        folder_services.require_manage(authority)
        key = read_idempotency_key(request)

        def work():
            batch = services.cancel_upload_batch(authority, batch_id)
            return 200, summary_body(batch, authority)

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="upload_batches.cancel",
            target_key=str(batch_id),
            canonical={},
            work=work,
        )
