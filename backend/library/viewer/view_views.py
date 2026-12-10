"""GET documents/{id}/view/ 와 view/content/ (API 명세서 5절, 확장 D57·D67): 열람 전용 문서 화면과 뷰어.

`search.allowed_documents` 한 곳이 판정하고 활성 READY 버전만 낸다. 거절은 모두 같은 404이고 응답에 시각이나 제목 같은 존재 신호가 없다.
옛 버전을 인용한 링크는 현재 활성 버전을 열고 `notice`에 바뀜 안내를 싣는다(화면은 강조하지 않는다).
"""

from django.http import HttpResponse
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from config.api_exceptions import InvalidInput
from config.query_params import parse_uuid
from library.documents import storage
from library.documents.models import DocumentVersion
from library.formats.registry import ALL_FORMATS
from library.viewer.base import ReadApiView
from library.viewer.chunk_views import file_url
from library.viewer.file_views import active_document


def _content_url(org_id, document, version):
    if document.format == "pdf":
        return file_url(org_id, document.id, version.id)
    return f"/api/v1/organizations/{org_id}/documents/{document.id}/view/content/"


def _notice(document, version, raw_cited):
    """인용 버전이 활성이 아니면 바뀜 안내. 인용 버전이 이 문서의 것이 아니면 없는 대상과 같은 404다."""
    if raw_cited is None:
        return None
    cited_id = parse_uuid(raw_cited)
    if cited_id is None:
        raise InvalidInput([{"field": "/version_id", "message": "UUID 형식이어야 합니다."}])
    if cited_id == version.id:
        return None
    cited = DocumentVersion.objects.filter(org_id=document.org_id, document_id=document.id, id=cited_id).first()
    if cited is None:
        raise NotFound()
    return {
        "cited_version_no": cited.version_no,
        "current_version_no": version.version_no,
        "message": f"문서가 바뀌었습니다. 인용한 v{cited.version_no} 대신 현재 v{version.version_no}을 보여 줍니다",
    }


class DocumentView(ReadApiView):
    def get(self, request, org_id, document_id):
        document, version = active_document(self, self.path_id(document_id))
        notice = _notice(document, version, request.query_params.get("version_id"))
        return Response(
            {
                "document": {"id": str(document.id), "title": document.title, "format": document.format},
                "version": {"id": str(version.id), "version_no": version.version_no},
                "viewer": ALL_FORMATS[document.format].viewer,
                "content_url": _content_url(document.org_id, document, version),
                "notice": notice,
            }
        )


class DocumentViewContent(ReadApiView):
    def get(self, request, org_id, document_id):
        _, version = active_document(self, self.path_id(document_id))
        if not version.html_storage_key:
            raise NotFound()
        try:
            with storage.open_original(version.html_storage_key) as handle:
                html = handle.read()
        except FileNotFoundError:
            raise NotFound() from None
        response = HttpResponse(html, content_type="text/html; charset=utf-8")
        response["X-Content-Type-Options"] = "nosniff"
        # 저장본은 정화를 마친 HTML이지만 직접 열어도 스크립트와 외부 자원이 돌지 못하게 한 겹 더 막는다. 정화 HTML은 style을 쓰지 않아 인라인 스타일도 허용하지 않는다.
        # 화면은 이 응답을 fetch로 읽어 iframe의 srcdoc에 넣는다(시스템 아키텍처 3.5). 응답 URL 자체를 프레임에 열지 않으므로 X-Frame-Options: DENY(미들웨어)를 그대로 둔다.
        response["Content-Security-Policy"] = "sandbox; default-src 'none'"
        return response
