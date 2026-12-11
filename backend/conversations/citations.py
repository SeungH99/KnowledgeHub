"""인용 표시 사본의 만들기·검사·내보내기(ERD 2.5 `citation_snapshots`, 확장 D43, eng 2회차 D3).

사본 한 건은 인용(또는 `evidence_only`의 근거 발췌) 하나의 문서명·버전·위치(locator)·근거 문단이다. 위치는 형식별 위치 종류 5개
(`library/formats/locator.py`) 중 하나이고 사본에 그대로 담는다. 응답 커밋 때 사본을 만드는 `build_snapshot`과 다시 열 때 내보내는
`public_citation`이 짝이고 `result`의 `citations[]`·`evidence[]` 항목 모양은 이 함수 하나가 정한다(eng 2회차 Section 2).
사본은 다시 열 때 재판정(현재 열람 ACL + 활성 색인)을 통과한 답에만 내보낸다(`conversations/reopen.py`).
"""

from uuid import UUID

from library.documents.models import ChunkBlock, Document, DocumentVersion
from library.formats import locator as locators
from library.viewer.chunk_views import file_url

KINDS = ("citation", "evidence")
_KEYS = {
    "id",
    "kind",
    "chunk_id",
    "document_id",
    "document_title",
    "version_id",
    "version_no",
    "locator",
    "location_label",
    "paragraphs",
}


def build_snapshot(chunk, citation_id, kind="citation"):
    """청크 하나의 인용 표시 사본. 위치는 첫 블록의 것이고 문단은 청크의 모든 블록이다."""
    blocks = list(ChunkBlock.objects.filter(chunk_id=chunk.id).order_by("block_index"))
    if not blocks:
        raise ValueError(f"블록이 없는 청크는 인용 사본을 만들 수 없습니다: {chunk.id}")
    document = Document.objects.get(pk=chunk.document_id)
    version = DocumentVersion.objects.get(pk=chunk.version_id)
    first = blocks[0].locator
    snapshot = {
        "id": citation_id,
        "kind": kind,
        "chunk_id": str(chunk.id),
        "document_id": str(document.id),
        "document_title": document.title,
        "version_id": str(version.id),
        "version_no": version.version_no,
        "locator": first,
        "location_label": locators.label(first),
        "paragraphs": [{"block_index": block.block_index, "text": block.text} for block in blocks],
    }
    validate_snapshot(snapshot)
    return snapshot


def _is_int(value, minimum):
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _check_uuid(value, name):
    if not isinstance(value, str):
        raise ValueError(f"{name}는 UUID 문자열이어야 합니다.")
    UUID(value)  # 형식이 틀리면 ValueError


def validate_snapshot(snapshot):
    """사본 한 건을 모든 종류에 같은 규칙으로 검사한다. 위치가 틀리면 InvalidLocator, 그 밖의 어긋남은 ValueError.

    다시 열 때 `chunk_id`를 UUID로 읽으므로 인용이 아닌 근거 발췌(`evidence`)도 ID 모양을 여기서 막는다. 저장된 뒤 틀린 값이 발견되면
    그 대화는 열 때마다 실패한다.
    """
    if not isinstance(snapshot, dict) or set(snapshot) != _KEYS:
        raise ValueError("인용 사본의 키가 맞지 않습니다.")
    if snapshot["kind"] not in KINDS:
        raise ValueError(f"알 수 없는 인용 사본 종류입니다: {snapshot['kind']!r}")
    for name in ("chunk_id", "document_id", "version_id"):
        _check_uuid(snapshot[name], name)
    for name in ("id", "document_title", "location_label"):
        if not isinstance(snapshot[name], str):
            raise ValueError(f"{name}는 문자열이어야 합니다.")
    if not _is_int(snapshot["version_no"], 1):
        raise ValueError("version_no는 1 이상의 정수여야 합니다.")
    locators.validate_locator(snapshot["locator"])
    paragraphs = snapshot["paragraphs"]
    if not isinstance(paragraphs, list):
        raise ValueError("paragraphs는 목록이어야 합니다.")
    for paragraph in paragraphs:
        if (
            not isinstance(paragraph, dict)
            or set(paragraph) != {"block_index", "text"}
            or not _is_int(paragraph["block_index"], 0)
            or not isinstance(paragraph["text"], str)
        ):
            raise ValueError("paragraphs 항목은 {block_index, text}여야 합니다.")


def public_citation(snapshot, org_id):
    """API 명세서 4절 `result.citations[]`·`evidence[]` 한 항목."""
    return {
        "id": snapshot["id"],
        "chunk_id": snapshot["chunk_id"],
        "document": {"id": snapshot["document_id"], "title": snapshot["document_title"]},
        "version": {"id": snapshot["version_id"], "version_no": snapshot["version_no"]},
        "locator": snapshot["locator"],
        "location_label": snapshot["location_label"],
        "paragraphs": snapshot["paragraphs"],
        "file_url": file_url(org_id, snapshot["document_id"], snapshot["version_id"]),
    }
