"""GET documents/{id}/versions/{vid}/file/ (API 명세서 5절): 활성 버전의 업로드 원본. PDF는 `Range` 206·416(pdf.js), 그 밖은 내려받기.

판정은 요청마다, 조각마다 `search.allowed_documents` 한 곳이다. 버전은 문서의 활성 버전이어야 한다. 없는 파일은 같은 404다.
"""

import mimetypes

from django.http import StreamingHttpResponse
from django.utils.http import content_disposition_header
from rest_framework.exceptions import NotFound

from config.problems import problem_response
from library.documents import storage
from library.documents.models import DocumentVersion
from library.viewer.base import NO_STORE_PRIVATE, ReadApiView
from library.viewer.ranges import UNSATISFIABLE, parse_range
from search.api import allowed_documents

_BLOCK = 64 * 1024


def active_document(view, document_id):
    """열람할 수 있는 문서와 그 활성 버전. 없으면 같은 404다."""
    document = allowed_documents(view.scope(), [document_id]).first()
    if document is None:
        raise NotFound()
    return document, DocumentVersion.objects.get(pk=document.active_version_id)


def _iter_range(handle, first, last):
    try:
        handle.seek(first)
        remaining = last - first + 1
        while remaining > 0:
            data = handle.read(min(_BLOCK, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data
    finally:
        handle.close()


def _content_type(document):
    if document.format == "pdf":
        return "application/pdf"
    return mimetypes.guess_type(document.title)[0] or "application/octet-stream"


class VersionFile(ReadApiView):
    def get(self, request, org_id, document_id, version_id):
        document, version = active_document(self, self.path_id(document_id))
        if self.path_id(version_id) != version.id:
            raise NotFound()
        try:
            handle = storage.open_original(version.storage_key)
        except FileNotFoundError:
            raise NotFound() from None
        size = version.byte_size
        attachment = document.format != "pdf" or request.query_params.get("download") == "1"

        byte_range = parse_range(request.headers.get("Range"), size) if document.format == "pdf" else None
        if byte_range == UNSATISFIABLE:
            handle.close()
            return problem_response(
                request, "REQUEST_FAILED", status=416, headers={"Content-Range": f"bytes */{size}", "Cache-Control": NO_STORE_PRIVATE}
            )
        first, last = byte_range if byte_range else (0, size - 1)
        response = StreamingHttpResponse(_iter_range(handle, first, last), status=206 if byte_range else 200)
        response["Content-Type"] = _content_type(document)
        response["Content-Length"] = str(last - first + 1)
        response["Content-Disposition"] = content_disposition_header(attachment, document.title)
        response["X-Content-Type-Options"] = "nosniff"
        if document.format == "pdf":
            response["Accept-Ranges"] = "bytes"
        if byte_range:
            response["Content-Range"] = f"bytes {first}-{last}/{size}"
        return response
