"""인용 대조(시스템 아키텍처 4.1 ⑧, OPEN-09, API 명세서 4절).

모델 응답의 인용마다 `search_result_index`로 `sent[]`의 청크를 찾고(이전 청크 인용도 같은 방식), `source`가 그 청크의 `kh:chunk:{id}`인지, 문단 범위
`[start, end)`가 청크 안인지, `cited_text`가 그 문단들의 text를 이은 값인지 확인한다. 이어 붙이는 글자는 문서가 밝히지 않아(공백 유무 모두 가능)
공백을 모두 지운 값끼리 비교한다. 인용 없는 text 블록은 세 갈래다(이슈 42, 2026-12-14).
1. 공백·구두점·목록 기호·줄바꿈만이면 연결 문구다. 글을 그대로 보존하려고 `citation_ids`가 빈 블록으로 남긴다(빈 문자열만 뺀다).
2. 공백을 뺀 12자 이하이고 숫자가 없고 부정·예외 표지가 없으면 연결 글로 허용하고 `citation_ids`가 빈 블록으로 남긴다("하고,", "입니다. 다만"을 버리면 문장이 끊긴다).
3. 그 밖은 주장이다.
주장이 하나라도 있거나 인용이 하나라도 어긋나면 답 전체가 실패다(문장 단위로 지우지 않는다). 응답 전체에 인용이 하나도 없으면(거절 문장 포함) 인용 대조 실패가
아니라 `NO_VERIFIED_CITATION`(중립 보류)이다. 검증된 인용이 0개여도 같다.
"""

import re
from dataclasses import dataclass, field
from uuid import UUID

CHECK_FAILED = "CITATION_CHECK_FAILED"
NO_VERIFIED_CITATION = "NO_VERIFIED_CITATION"

# 글자(낱말 문자)가 하나도 없고, 번호 목록 표식("1.", "2)")만 허용한다. 숫자 한 글자("1")나 "100원"은 연결 문구가 아니다.
_CONNECTOR = re.compile(r"(?:[\s\W_]|\d{1,2}[.)])*")

# 연결 글 허용 조건(이슈 42). 공백을 뺀 글자 수 상한, 숫자 금지, 부정·예외 표지 금지. 표지는 짧아도 뜻을 바꾸므로(예: "지 않습니다.") 하나라도 있으면 주장으로 본다.
GLUE_MAX_CHARS = 12
_DIGIT = re.compile(r"\d")
_NEGATION = re.compile(r"않|못|없|아니|아닙|아닌|금지|제외|불가|마세요|(?<![가-힣])안(?![가-힣])|안[되돼됩됐]")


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


def is_glue(text):
    """인용 없는 짧은 연결 글: 공백 뺀 12자 이하, 숫자 없음, 부정·예외 표지 없음."""
    return len(_squash(text)) <= GLUE_MAX_CHARS and not _DIGIT.search(text) and not _NEGATION.search(text)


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
    if not any(part.citations for part in parts):
        return Verification(False, NO_VERIFIED_CITATION)
    cited_chunk_ids = []
    blocks = []
    for part in parts:
        if not part.citations:
            if is_connector(part.text):
                # 모델 글을 그대로 보존한다: 화면이 블록을 한 흐름으로 이어 붙이므로 공백·"\n\n"도 제자리에 남긴다(빈 문자열은 보탤 글이 없어 뺀다).
                if part.text:
                    blocks.append({"text": part.text, "citation_ids": []})
                continue
            if is_glue(part.text):
                blocks.append({"text": part.text, "citation_ids": []})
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
