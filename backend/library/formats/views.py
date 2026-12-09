"""형식 표 API(API 명세서 3절 `formats/`). 이 배포에 켜진 형식만 준다. 프런트는 아이콘, 편집기, 뷰어를 이 표로 고른다."""

from rest_framework.views import APIView

from config.pagination import PagePagination
from library.formats import registry
from organizations.access import ANY_ROLE, OrganizationScopedMixin


def format_body(definition):
    return {
        "format": definition.name,
        "label": definition.label,
        "extensions": list(definition.extensions),
        "magic_summary": definition.magic_summary,
        "locator_kind": definition.locator_kind,
        "viewer": definition.viewer,
        "edit_grade": definition.edit_grade,
        "max_bytes": registry.max_bytes(definition.name),
        "icon_key": definition.icon_key,
    }


class FormatCollection(OrganizationScopedMixin, APIView):
    allowed_roles = ANY_ROLE

    def get(self, request, org_id):
        paginator = PagePagination()
        page = paginator.paginate_queryset(registry.enabled_formats(), request, view=self)
        return paginator.get_paginated_response([format_body(definition) for definition in page])
