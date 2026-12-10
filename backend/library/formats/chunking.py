"""청킹(시스템 아키텍처 5.3절, ERD Chunk·ChunkBlock, 확장 D43).

PDF는 한 쪽 안의 연속 문단을, 그 밖의 형식은 문서 안의 연속 블록을 묶는다(Excel·CSV 행 창은 3단계). 청크의 `ordinal`은 문서(색인 작업)
안에서 0부터 매기는 순번이고, 청크의 위치는 첫 블록의 locator다(쪽 번호 열은 없다). 블록 하나는 쪼개지 않는다.
"""

from dataclasses import dataclass

from django.conf import settings

from library.formats import registry


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    blocks: tuple

    @property
    def text(self):
        """Chunk.text(키워드 색인 대상): 블록 글자를 \\n으로 이은 값."""
        return "\n".join(block.text for block in self.blocks)

    @property
    def locator(self):
        return self.blocks[0].locator


def _page_of(block):
    return block.locator["page"]


def chunk_blocks(format_name, blocks, max_chars=None):
    """블록 목록을 청크 목록으로 묶는다. max_chars를 안 주면 설정 CHUNK_MAX_CHARS다."""
    limit = settings.CHUNK_MAX_CHARS if max_chars is None else max_chars
    per_page = registry.ALL_FORMATS[format_name].chunk_scope == "page"

    chunks, current, length = [], [], 0

    def flush():
        nonlocal current, length
        if current:
            chunks.append(Chunk(len(chunks), tuple(current)))
        current, length = [], 0

    for block in blocks:
        crosses_page = per_page and current and _page_of(block) != _page_of(current[-1])
        too_long = current and length + 1 + len(block.text) > limit
        if crosses_page or too_long:
            flush()
        length += len(block.text) + (1 if current else 0)
        current.append(block)
    flush()
    return chunks
