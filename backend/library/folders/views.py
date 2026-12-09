"""폴더 API(API 명세서 3절). 읽기와 쓰기 모두 ADMIN만이다(MEMBER·DEMO 가시성 `visible_folders`는 이슈 7).

쓰기는 모두 Idempotency-Key가 필수이고 run_idempotent 안에서 서비스를 부른다. 역할 판정은 요청마다 AdminScope로 다시 계산해
멱등 재생 앞에서 한다(API 명세서 8절 3항). 서비스 안에서도 같은 판정을 한 번 더 한다.
"""

from django.db.models import Exists, OuterRef
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from config.api_exceptions import InvalidInput
from config.pagination import PagePagination
from config.query_params import parse_uuid
from idempotency.service import read_idempotency_key, run_idempotent
from library.folders import services
from library.folders.authority import admin_authority
from library.folders.models import Folder
from library.folders.serializers import (
    CreateFolderSerializer,
    MoveFolderSerializer,
    UpdateFolderSerializer,
    department_ids_by_folder,
    folder_body,
    scope_json,
    scope_of,
)
from organizations.access import OrganizationScopedMixin
from organizations.models import Role


def serialize_folder(folder):
    has_children = Folder.objects.filter(parent_id=folder.id, deleted_at__isnull=True).exists()
    return folder_body(folder, has_children=has_children, department_ids=department_ids_by_folder([folder])[folder.id])


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


class FolderApiView(OrganizationScopedMixin, APIView):
    allowed_roles = (Role.ADMIN,)

    def authority(self):
        return admin_authority(self.membership)

    @staticmethod
    def path_folder_id(raw):
        """경로의 폴더 ID. 형식이 틀리면 없는 폴더와 같은 404다."""
        folder_id = parse_uuid(raw)
        if folder_id is None:
            raise NotFound()
        return folder_id


class FolderCollection(FolderApiView):
    def get(self, request, org_id):
        raw_parent = request.query_params.get("parent_id")
        if raw_parent is None:
            parent_filter = {"parent__isnull": True}
        else:
            parent_id = parse_uuid(raw_parent)
            if parent_id is None:
                raise InvalidInput([{"field": "/parent_id", "message": "UUID 형식이어야 합니다."}])
            parent_filter = {"parent_id": parent_id}
        children = Folder.objects.filter(parent_id=OuterRef("id"), deleted_at__isnull=True)
        queryset = (
            Folder.objects.filter(org_id=self.organization_id, deleted_at__isnull=True, **parent_filter)
            .annotate(has_children=Exists(children))
            .order_by("name", "id")
        )
        paginator = PagePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        departments = department_ids_by_folder(page)
        return paginator.get_paginated_response(
            [folder_body(folder, has_children=folder.has_children, department_ids=departments[folder.id]) for folder in page]
        )

    def post(self, request, org_id):
        authority = self.authority()
        services.require_manage(authority)
        key = read_idempotency_key(request)
        serializer = CreateFolderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        scope = scope_of(data["default_scope"]) if "default_scope" in data else None

        def work():
            folder = services.create_folder(authority, data["parent_id"], data["name"], scope)
            return 201, serialize_folder(folder)

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="folders.create",
            target_key="collection",
            canonical={
                "parent_id": str(data["parent_id"]),
                "name": data["name"],
                "default_scope": scope_json(scope) if scope else None,
            },
            work=work,
        )


class FolderDetail(FolderApiView):
    def patch(self, request, org_id, folder_id):
        folder_id = self.path_folder_id(folder_id)
        authority = self.authority()
        services.require_manage(authority)
        key = read_idempotency_key(request)
        serializer = UpdateFolderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        scope = scope_of(data["default_scope"]) if "default_scope" in data else None
        if scope is not None:
            services.require_org_all(authority)

        def work():
            if scope is not None:
                folder = services.set_default_scope(authority, folder_id, scope)
            else:
                folder = services.rename_folder(authority, folder_id, data["name"])
            return 200, serialize_folder(folder)

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="folders.update",
            target_key=str(folder_id),
            canonical={"name": data.get("name"), "default_scope": scope_json(scope) if scope else None},
            work=work,
        )

    def delete(self, request, org_id, folder_id):
        folder_id = self.path_folder_id(folder_id)
        authority = self.authority()
        services.require_org_all(authority)
        key = read_idempotency_key(request)

        def work():
            folder = services.delete_folder(authority, folder_id)
            return 200, {"id": str(folder.id), "deleted_at": iso(folder.deleted_at)}

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="folders.delete",
            target_key=str(folder_id),
            canonical={},
            work=work,
        )


class FolderMove(FolderApiView):
    def post(self, request, org_id, folder_id):
        folder_id = self.path_folder_id(folder_id)
        authority = self.authority()
        services.require_org_all(authority)
        key = read_idempotency_key(request)
        serializer = MoveFolderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_parent_id = serializer.validated_data["new_parent_id"]

        def work():
            folder = services.move_folder(authority, folder_id, new_parent_id)
            return 200, serialize_folder(folder)

        return run_idempotent(
            request,
            key=key,
            membership=self.membership,
            operation="folders.move",
            target_key=str(folder_id),
            canonical={"new_parent_id": str(new_parent_id)},
            work=work,
        )
