"""PDF(.pdf) 형식 모듈(pdfplumber). 줄을 세로 간격으로 문단으로 묶은 것이 블록이고, 위치는 `page` {page, para, bbox}다.

page는 1부터인 PDF 쪽 번호, para는 쪽 안 1부터 순번, bbox는 문단을 둘러싼 상자(pt, 쪽 왼쪽 위가 원점이고 y는 아래로 늘어난다.
pdfplumber의 x0, top, x1, bottom과 같다. pdf.js 좌표(왼쪽 아래 원점)로의 변환은 뷰어가 쪽 높이로 한다).
"""

import itertools
import statistics

import pdfplumber
from django.conf import settings
from pdfminer.pdfpage import PDFPage

from library.formats.blocks import Block, render_blocks
from library.formats.errors import PdfPageLimitExceeded

# 같은 문단으로 묶을 줄 간격의 한계: 쪽 안 줄 간격 중앙값의 몇 배까지인가(0단계 스파이크 값).
PARAGRAPH_GAP_RATIO = 1.35
DEFAULT_LINE_PITCH = 15.0


def _paragraph_groups(lines):
    tops = [line["top"] for line in lines]
    pitches = [after - before for before, after in zip(tops, tops[1:]) if after - before > 0.5]
    pitch = statistics.median(pitches) if pitches else DEFAULT_LINE_PITCH
    groups = [[lines[0]]]
    for line in lines[1:]:
        if line["top"] - groups[-1][-1]["top"] > PARAGRAPH_GAP_RATIO * pitch:
            groups.append([line])
        else:
            groups[-1].append(line)
    return groups


def _page_blocks(page, number):
    lines = page.extract_text_lines(return_chars=False)
    lines.sort(key=lambda line: (round(line["top"]), line["x0"]))
    blocks = []
    if not lines:
        return blocks
    for group in _paragraph_groups(lines):
        text = " ".join(" ".join(line["text"] for line in group).split())
        if not text:
            continue
        bbox = {
            "x0": round(min(line["x0"] for line in group), 1),
            "y0": round(min(line["top"] for line in group), 1),
            "x1": round(max(line["x1"] for line in group), 1),
            "y1": round(max(line["bottom"] for line in group), 1),
        }
        blocks.append(Block(text, {"kind": "page", "page": number, "para": len(blocks) + 1, "bbox": bbox}))
    return blocks


def _check_page_limit(document):
    """쪽 수가 PDF_MAX_PAGES를 넘으면 한 쪽도 읽기 전에 실패한다. 한도보다 한 쪽만 더 세고 멈추므로 쪽이 수만 개인 파일도 싸게 걸러진다."""
    limit = settings.PDF_MAX_PAGES
    if sum(1 for _ in itertools.islice(PDFPage.create_pages(document.doc), limit + 1)) > limit:
        raise PdfPageLimitExceeded(f"PDF 쪽 수가 한도 {limit}쪽을 넘었습니다.")


def parse(path):
    blocks = []
    with pdfplumber.open(path) as document:
        _check_page_limit(document)
        pages = document.pages
        for number in range(1, len(pages) + 1):
            page = pages[number - 1]
            blocks.extend(_page_blocks(page, number))
            # pdfplumber는 Page 객체에 글자·줄 같은 캐시를 매단다. flush_cache()만으로는 안 풀려서 300쪽에 857 MiB가 되고,
            # 목록의 참조를 끊으면 80 MiB다(0단계 측정 기록 2절). 처리한 쪽은 목록에서 버린다.
            page.flush_cache()
            pages[number - 1] = None
            del page
    return blocks


def to_html(blocks):
    return render_blocks(blocks)
