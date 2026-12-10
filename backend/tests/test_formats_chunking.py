"""청킹(시스템 아키텍처 5.3절, ERD Chunk·ChunkBlock, 확장 D43). PDF는 한 쪽 안 연속 문단, 그 밖은 문서 안 연속 블록."""

import random

import pytest
from django.conf import settings

from library.formats import chunking, locator
from library.formats.blocks import Block


def page_block(page, para, text="가" * 100, bbox=True):
    loc = {"kind": "page", "page": page, "para": para}
    if bbox:
        loc["bbox"] = {"x0": 56.0, "y0": 60.0 + para, "x1": 500.0, "y1": 80.0 + para}
    return Block(text, loc)


def line_block(start, text="가" * 100):
    return Block(text, {"kind": "line", "start": start, "end": start})


def test_the_default_chunk_size_is_a_setting():
    assert settings.CHUNK_MAX_CHARS == 800


def test_no_blocks_no_chunks():
    assert chunking.chunk_blocks("txt", []) == []


def test_consecutive_blocks_are_joined_until_the_size_limit(settings):
    settings.CHUNK_MAX_CHARS = 250
    blocks = [line_block(i) for i in range(1, 6)]  # 100자씩, 줄바꿈 1자

    chunks = chunking.chunk_blocks("txt", blocks)

    assert [len(c.blocks) for c in chunks] == [2, 2, 1]
    assert [c.ordinal for c in chunks] == [0, 1, 2]


def test_chunk_text_is_the_block_texts_joined_by_newline():
    chunks = chunking.chunk_blocks("txt", [line_block(1, "첫째"), line_block(3, "둘째")])

    assert chunks[0].text == "첫째\n둘째"


def test_chunk_location_is_the_first_blocks_locator():
    blocks = [line_block(1, "첫째"), line_block(3, "둘째")]

    assert chunking.chunk_blocks("txt", blocks)[0].locator == blocks[0].locator


def test_a_block_longer_than_the_limit_is_kept_whole_in_its_own_chunk(settings):
    settings.CHUNK_MAX_CHARS = 50
    blocks = [line_block(1, "가" * 10), line_block(3, "나" * 200), line_block(5, "다" * 10)]

    chunks = chunking.chunk_blocks("txt", blocks)

    assert [[b.text[0] for b in c.blocks] for c in chunks] == [["가"], ["나"], ["다"]]


def test_pdf_chunks_never_cross_a_page_boundary_even_when_they_would_fit(settings):
    settings.CHUNK_MAX_CHARS = 10_000
    blocks = [page_block(1, 1), page_block(1, 2), page_block(2, 1), page_block(2, 2), page_block(3, 1)]

    chunks = chunking.chunk_blocks("pdf", blocks)

    assert [[(b.locator["page"], b.locator["para"]) for b in c.blocks] for c in chunks] == [
        [(1, 1), (1, 2)],
        [(2, 1), (2, 2)],
        [(3, 1)],
    ]
    assert [c.ordinal for c in chunks] == [0, 1, 2]


def test_other_formats_do_cross_what_pdf_would_treat_as_a_boundary(settings):
    settings.CHUNK_MAX_CHARS = 10_000
    blocks = [line_block(1), line_block(3)]

    assert len(chunking.chunk_blocks("txt", blocks)) == 1
    assert len(chunking.chunk_blocks("md", blocks)) == 1


def test_pdf_paragraph_locators_keep_their_bbox_in_the_chunk_blocks():
    blocks = [page_block(1, 1), page_block(1, 2, bbox=False)]

    chunk = chunking.chunk_blocks("pdf", blocks)[0]

    assert "bbox" in chunk.blocks[0].locator
    assert "bbox" not in chunk.blocks[1].locator
    assert chunk.locator == blocks[0].locator
    for block in chunk.blocks:
        locator.validate_locator(block.locator)


def test_pdf_page_split_follows_page_changes_not_page_numbers_being_adjacent(settings):
    settings.CHUNK_MAX_CHARS = 10_000
    blocks = [page_block(1, 1), page_block(4, 1)]

    assert len(chunking.chunk_blocks("pdf", blocks)) == 2


@pytest.mark.parametrize("fmt", ["pdf", "txt", "md"])
def test_every_block_appears_exactly_once_in_order(fmt, settings):
    settings.CHUNK_MAX_CHARS = 300
    rng = random.Random(7)
    blocks = []
    for page in range(1, 6):
        for para in range(1, rng.randint(2, 6)):
            text = "다" * rng.randint(20, 400)
            if fmt == "pdf":
                blocks.append(page_block(page, para, text))
            elif fmt == "txt":
                blocks.append(line_block(len(blocks) + 1, text))
            else:
                blocks.append(Block(text, {"kind": "heading", "path": [], "para": len(blocks) + 1}))

    chunks = chunking.chunk_blocks(fmt, blocks)

    assert [b for c in chunks for b in c.blocks] == blocks
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    for chunk in chunks:
        assert len(chunk.blocks) == 1 or len(chunk.text) <= 300
