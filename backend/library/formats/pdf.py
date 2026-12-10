"""PDF(.pdf) 형식 모듈(pdfplumber). 줄을 세로 간격으로 문단으로 묶은 것이 블록이고, 위치는 `page` {page, para, bbox}다.

page는 1부터인 PDF 쪽 번호, para는 쪽 안 1부터 순번, bbox는 문단을 둘러싼 상자(pt, 쪽 왼쪽 위가 원점이고 y는 아래로 늘어난다.
pdfplumber의 x0, top, x1, bottom과 같다. pdf.js 좌표(왼쪽 아래 원점)로의 변환은 뷰어가 쪽 높이로 한다).

다단 쪽: 한 줄 안에서 가로로 크게 벌어진 낱말 무리는 다른 조각(단)으로 갈라 읽는다. 쪽 너비의 절반쯤 이하인 조각들이 서로 가로로 겹치지
않는 둘 이상의 묶음이고 세로로도 겹쳐 있으면 다단 구간이다. 다단 구간은 왼쪽 단 전체, 오른쪽 단 전체 순서로 읽고 단마다 따로 문단을 묶는다.
쪽 전체 너비의 줄(제목 등)은 단 구간 사이의 경계가 된다. 단이 아닌 쪽은 위에서 아래로 한 흐름으로 읽는다.
"""

import itertools
import statistics

import pdfplumber
from django.conf import settings
from pdfminer.pdfdocument import PDFDocument, PDFEncryptionError, PDFPasswordIncorrect
from pdfminer.pdfexceptions import PDFException
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser

from library.formats.blocks import Block, render_blocks
from library.formats.errors import PdfPageLimitExceeded

# 같은 문단으로 묶을 줄 간격의 한계: 쪽 안 줄 간격 중앙값의 몇 배까지인가(0단계 스파이크 값).
PARAGRAPH_GAP_RATIO = 1.35
DEFAULT_LINE_PITCH = 15.0
ROW_TOLERANCE = 3.0  # 같은 줄로 볼 낱말 top 차이(pt, pdfplumber y_tolerance 기본값과 같다)
COLUMN_GAP = 15.0  # 한 줄 안에서 낱말 사이가 이보다 넓으면 다른 조각이다(보통 낱말 간격은 3pt 안팎, 단 사이 여백은 그보다 훨씬 넓다)
NARROW_RATIO = 0.55  # 쪽 너비의 이 비율 이하인 조각만 단 후보다


def _segments(page):
    """낱말을 줄로 모으고 줄을 가로로 크게 벌어진 곳에서 갈라 조각(segment) 목록을 만든다."""
    words = page.extract_words()
    words.sort(key=lambda word: (word["top"], word["x0"]))
    rows = []
    for word in words:
        if rows and word["top"] - rows[-1][0]["top"] <= ROW_TOLERANCE:
            rows[-1].append(word)
        else:
            rows.append([word])
    segments = []
    for row in rows:
        row.sort(key=lambda word: word["x0"])
        piece = [row[0]]
        for word in row[1:]:
            if word["x0"] - piece[-1]["x1"] > COLUMN_GAP:
                segments.append(_segment(piece))
                piece = []
            piece.append(word)
        segments.append(_segment(piece))
    return segments


def _segment(words):
    return {
        "text": " ".join(word["text"] for word in words),
        "x0": min(word["x0"] for word in words),
        "x1": max(word["x1"] for word in words),
        "top": min(word["top"] for word in words),
        "bottom": max(word["bottom"] for word in words),
    }


def _overlaps_vertically(first, second):
    return first["top"] < second["bottom"] and second["top"] < first["bottom"]


def _columns(run):
    """좁은 조각 연속 구간이 다단이면 단마다의 조각 목록(왼쪽 단부터)을, 아니면 None을 돌려준다."""
    clusters = []
    for segment in sorted(run, key=lambda s: s["x0"]):
        if clusters and segment["x0"] < clusters[-1]["x1"]:
            clusters[-1]["segments"].append(segment)
            clusters[-1]["x1"] = max(clusters[-1]["x1"], segment["x1"])
        else:
            clusters.append({"x1": segment["x1"], "segments": [segment]})
    if len(clusters) < 2:
        return None
    # 서로 다른 단의 조각이 같은 높이에 있어야 단이다(가운데 제목 아래 왼쪽 짧은 줄은 단이 아니다).
    side_by_side = any(
        _overlaps_vertically(a, b)
        for index, first in enumerate(clusters)
        for second in clusters[index + 1 :]
        for a in first["segments"]
        for b in second["segments"]
    )
    if not side_by_side:
        return None
    return [sorted(cluster["segments"], key=lambda s: (round(s["top"]), s["x0"])) for cluster in clusters]


def _streams(segments, page_width):
    """읽는 순서의 흐름 목록. 흐름 하나는 문단을 묶을 때 위아래로 이어지는 조각들이다."""
    ordered = sorted(segments, key=lambda s: (round(s["top"]), s["x0"]))
    streams, current, run = [], [], []

    def flush_run():
        nonlocal current, run
        if not run:
            return
        columns = _columns(run)
        if columns is None:
            current.extend(run)
        else:
            if current:
                streams.append(current)
                current = []
            streams.extend(columns)
        run = []

    for segment in ordered:
        if segment["x1"] - segment["x0"] <= NARROW_RATIO * page_width:
            run.append(segment)
        else:
            flush_run()
            current.append(segment)
    flush_run()
    if current:
        streams.append(current)
    return streams


def _line_pitch(streams):
    pitches = [
        after["top"] - before["top"]
        for stream in streams
        for before, after in zip(stream, stream[1:])
        if after["top"] - before["top"] > 0.5
    ]
    return statistics.median(pitches) if pitches else DEFAULT_LINE_PITCH


def _paragraph_groups(stream, pitch):
    groups = [[stream[0]]]
    for segment in stream[1:]:
        if segment["top"] - groups[-1][-1]["top"] > PARAGRAPH_GAP_RATIO * pitch:
            groups.append([segment])
        else:
            groups[-1].append(segment)
    return groups


def _page_blocks(page, number):
    segments = _segments(page)
    blocks = []
    if not segments:
        return blocks
    streams = _streams(segments, float(page.width))
    pitch = _line_pitch(streams)
    for stream in streams:
        for group in _paragraph_groups(stream, pitch):
            text = " ".join(" ".join(segment["text"] for segment in group).split())
            if not text:
                continue
            bbox = {
                "x0": round(min(segment["x0"] for segment in group), 1),
                "y0": round(min(segment["top"] for segment in group), 1),
                "x1": round(max(segment["x1"] for segment in group), 1),
                "y1": round(max(segment["bottom"] for segment in group), 1),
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
            # pdfplumber는 Page 객체에 글자·낱말 캐시를 매단다. 처리한 쪽은 캐시를 비우고 목록에서 버린다(0단계 구현 규칙).
            # 메모리 수치(같은 표기로 README, tests/test_formats_pdf_memory.py에도 있다):
            #   0단계 측정 기록 2절(extract_text_lines, 300쪽): 쪽 객체 버림 80 MiB, flush_cache()만 857 MiB, 정리 없음 1,365 MiB.
            #   이 구현(extract_words, 이슈 4가 합성 100쪽의 VmHWM으로 다시 잼): 버림 51.2 MiB, flush_cache()만 51.2 MiB, 정리 없음 449.1 MiB.
            # 이 구현에서는 flush_cache()만으로도 100쪽 51 MiB라 버림의 효과는 메모리 시험이 아니라 쪽 객체 생존 시험이 막는다.
            page.flush_cache()
            pages[number - 1] = None
            del page
    return blocks


def to_html(blocks):
    return render_blocks(blocks)


def is_encrypted(file):
    """암호가 걸린 PDF인가(접수 단계의 동기 검사, PDF_ENCRYPTED). 파일 객체의 위치는 처음으로 되돌린다.

    trailer의 Encrypt 항목만 본다(쪽 내용은 읽지 않는다). 구조가 깨져 열 수 없는 파일은 여기서 판단하지 않는다.
    손상(PDF_CORRUPTED)은 워커의 파서가 작업 실패로 낸다.
    """
    file.seek(0)
    try:
        return PDFDocument(PDFParser(file)).encryption is not None
    except (PDFPasswordIncorrect, PDFEncryptionError):
        # 표준이 아닌 암호 처리기(인증서 방식 /Adobe.PubSec 등)는 PDFEncryptionNotSupported(PDFEncryptionError의 하위)를 던진다. 암호 PDF다.
        return True
    except (PDFException, ValueError, KeyError, TypeError, AssertionError):
        return False
    finally:
        file.seek(0)
