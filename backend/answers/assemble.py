"""모델 입력 조립(시스템 아키텍처 4.1 ⑥). 허용 청크만 읽어 `search_result`로 만들고, 조립한 순서가 `sent[]`다.

청크 읽기는 `search.allowed_chunks`(ACL 한 곳)를 거친다. 후보 검색 뒤에 한 번 더 거르는 셈이지만 같은 질의 안에서 다시 읽는 값이라 비용이 작고,
후보와 이전 청크 모두 같은 함수 하나로 읽어 ACL 판정이 여기서 갈라지지 않는다.
"""

from dataclasses import dataclass

from answers.prompt import SYSTEM_PROMPT
from answers.providers.base import GenerationRequest, SearchResultInput
from answers.verify import SentChunk
from library.documents.models import ChunkBlock, Document, DocumentVersion
from library.formats import locator as locators
from search.api import allowed_chunks


@dataclass(frozen=True)
class LoadedChunk:
    chunk: object
    document_title: str
    version_no: int
    location_label: str
    paragraphs: list


def load_chunks(scope, chunk_ids):
    """chunk_ids 중 scope가 열람할 수 있고 활성 색인에 속한 청크를 ids의 순서대로 낸다. 중복은 먼저 나온 것만 둔다."""
    ordered = list(dict.fromkeys(chunk_ids))
    if not ordered:
        return []
    chunks = {chunk.id: chunk for chunk in allowed_chunks(scope, ordered)}
    documents = Document.objects.in_bulk({chunk.document_id for chunk in chunks.values()})
    versions = DocumentVersion.objects.in_bulk({chunk.version_id for chunk in chunks.values()})
    blocks = {}
    for block in ChunkBlock.objects.filter(chunk_id__in=list(chunks)).order_by("chunk_id", "block_index"):
        blocks.setdefault(block.chunk_id, []).append(block)
    loaded = []
    for chunk_id in ordered:
        chunk = chunks.get(chunk_id)
        if chunk is None or not blocks.get(chunk_id):
            continue
        chunk_blocks = blocks[chunk_id]
        loaded.append(
            LoadedChunk(
                chunk=chunk,
                document_title=documents[chunk.document_id].title,
                version_no=versions[chunk.version_id].version_no,
                location_label=locators.label(chunk_blocks[0].locator),
                paragraphs=[block.text for block in chunk_blocks],
            )
        )
    return loaded


def build_request(question, prior_questions, loaded):
    results = [
        SearchResultInput(
            source=f"kh:chunk:{item.chunk.id}",
            title=f"{item.document_title} (v{item.version_no}) · {item.location_label}",
            paragraphs=item.paragraphs,
        )
        for item in loaded
    ]
    return GenerationRequest(SYSTEM_PROMPT, list(prior_questions), question, results)


def sent_of(loaded):
    """인용 대조의 기준 `sent[]`: 요청 안 `search_result` 순서의 (청크 ID, 문단)."""
    return [SentChunk(item.chunk.id, item.paragraphs) for item in loaded]
