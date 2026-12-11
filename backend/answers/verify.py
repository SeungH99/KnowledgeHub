"""인용 대조(시스템 아키텍처 4.1 ⑧, OPEN-09, API 명세서 4절).

모델 응답의 인용마다 `search_result_index`로 `sent[]`의 청크를 찾고(이전 청크 인용도 같은 방식), `source`가 그 청크의 `kh:chunk:{id}`인지, 문단 범위
`[start, end)`가 청크 안인지, `cited_text`가 그 문단들의 text를 이은 값인지 확인한다. 이어 붙이는 글자는 문서가 밝히지 않아(공백 유무 모두 가능)
공백을 모두 지운 값끼리 비교한다. 인용 없는 text 블록은 공백·구두점·목록 기호·줄바꿈만이면 연결 문구로 보고 버리고, 그 밖은 주장이다.
하나라도 어긋나면 답 전체가 실패다(문장 단위로 지우지 않는다). 검증된 인용이 0개면 `NO_VERIFIED_CITATION`이다.
"""

import re
from dataclasses import dataclass, field
from uuid import UUID

CHECK_FAILED = "CITATION_CHECK_FAILED"
NO_VERIFIED_CITATION = "NO_VERIFIED_CITATION"

# 글자(낱말 문자)가 하나도 없고, 번호 목록 표식("1.", "2)")만 허용한다. 숫자 한 글자("1")나 "100원"은 연결 문구가 아니다.
_CONNECTOR = re.compile(r"(?:[\s\W_]|\d{1,2}[.)])*")


@dataclass(frozen=True)
class SentChunk:
    """모델에 보낸 청크 하나(`sent[]`의 항목). `paragraphs`는 그 청크의 문단(ChunkBlock) 텍스트이고 `search_result`의 content 순서와 같다."""

    chunk_id: UUID
    paragraphs: list


@dataclass(frozen=True)
class Verification:
    ok: bool
    failure: str | None = None
    blocks: list = field(default_factory=list)  # [{"text": ..., "citation_ids": ["c1"]}]
    cited_chunk_ids: list = field(default_factory=list)  # 인용 번호(c1, c2, ...) 순서의 청크 ID


def is_connector(text):
    return _CONNECTOR.fullmatch(text) is not None


def _squash(text):
    return "".join(text.split())


def _verified_chunk(citation, sent):
    """인용이 맞으면 그 청크(SentChunk), 아니면 None."""
    index = citation.search_result_index
    if not 0 <= index < len(sent):
        return None
    chunk = sent[index]
    if citation.source != f"kh:chunk:{chunk.chunk_id}":
        return None
    if not 0 <= citation.start_block_index < citation.end_block_index <= len(chunk.paragraphs):
        return None
    paragraphs = chunk.paragraphs[citation.start_block_index : citation.end_block_index]
    if _squash(citation.cited_text) != _squash("".join(paragraphs)):
        return None
    return chunk


def verify(parts, sent):
    cited_chunk_ids = []
    blocks = []
    for part in parts:
        if not part.citations:
            if is_connector(part.text):
                continue
            return Verification(False, CHECK_FAILED)
        citation_ids = []
        for citation in part.citations:
            chunk = _verified_chunk(citation, sent)
            if chunk is None:
                return Verification(False, CHECK_FAILED)
            if chunk.chunk_id not in cited_chunk_ids:
                cited_chunk_ids.append(chunk.chunk_id)
            citation_id = f"c{cited_chunk_ids.index(chunk.chunk_id) + 1}"
            if citation_id not in citation_ids:
                citation_ids.append(citation_id)
        blocks.append({"text": part.text, "citation_ids": citation_ids})
    if not cited_chunk_ids:
        return Verification(False, NO_VERIFIED_CITATION)
    return Verification(True, None, blocks, cited_chunk_ids)
