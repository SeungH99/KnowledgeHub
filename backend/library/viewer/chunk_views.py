"""GET chunks/{chunk_id}/ (API 명세서 5절, 시스템 아키텍처 4.4): 인용 패널의 근거 부분. 요청마다 열람 ACL과 활성 색인 소속을 판정한다."""

from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from library.documents.models import ChunkBlock, Document, DocumentVersion
from library.formats import locator
from library.viewer.base import ReadApiView
from search.api import allowed_chunks


def file_url(org_id, document_id, version_id):
    return f"/api/v1/organizations/{org_id}/documents/{document_id}/versions/{version_id}/file/"


class ChunkDetail(ReadApiView):
    def get(self, request, org_id, chunk_id):
        chunk = allowed_chunks(self.scope(), [self.path_id(chunk_id)]).first()
        if chunk is None:
            raise NotFound()
        document = Document.objects.get(pk=chunk.document_id)
        version = DocumentVersion.objects.get(pk=chunk.version_id)
        blocks = list(ChunkBlock.objects.filter(chunk_id=chunk.id).order_by("block_index"))
        if not blocks:
            # 블록이 없는 청크는 인용할 위치가 없어 읽을 수 없는 청크와 같다.
            raise NotFound()
        first = blocks[0].locator
        return Response(
            {
                "chunk_id": str(chunk.id),
                "document": {"id": str(document.id), "title": document.title, "format": document.format},
                "version": {"id": str(version.id), "version_no": version.version_no},
                "locator": first,
                "location_label": locator.label(first),
                "blocks": [{"block_index": block.block_index, "text": block.text, "locator": block.locator} for block in blocks],
                "file_url": file_url(document.org_id, document.id, version.id),
            }
        )
