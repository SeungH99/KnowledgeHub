"""열람 API(청크, 문서 화면, 원문)의 공통 기반. 모든 응답은 `Cache-Control: no-store, private`이고 요청마다 판정한다(확장 D57, API 명세서 5절).

판정은 `search.allowed_documents`·`search.allowed_chunks` 한 곳이다. 없는·권한 없는·지운·저장 전·파일 대기·활성 색인이 없는 문서는 같은 404다.
캐시 헤더는 거절(404)과 인증 실패(401)에도 붙여 성공 응답과 구별되지 않게 한다.
"""

from rest_framework.exceptions import NotFound
from rest_framework.views import APIView

from config.query_params import parse_uuid
from organizations.access import ANY_ROLE, OrganizationScopedMixin
from search.scope import AccessScope

NO_STORE_PRIVATE = "no-store, private"


class ReadApiView(OrganizationScopedMixin, APIView):
    allowed_roles = ANY_ROLE

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = NO_STORE_PRIVATE
        return response

    def scope(self):
        return AccessScope(org_id=self.organization_id, user_id=self.request.user.id)

    @staticmethod
    def path_id(raw):
        """경로의 ID. 형식이 틀리면 없는 대상과 같은 404다."""
        parsed = parse_uuid(raw)
        if parsed is None:
            raise NotFound()
        return parsed
