"""형식 시험용 합성 문서 생성기. 전부 가상 회사 '새봄유통'의 허구 문서이고 큰 파일은 저장소에 넣지 않고 시험이 만들어 쓴다.

0단계 스파이크(spike/parsers/gen_samples.py)의 PDF 생성기를 줄여 옮겼다. 한글 글꼴 파일을 저장소에 넣지 않으려고 ReportLab 내장
CJK 글꼴(HYSMyeongJo-Medium, 글꼴을 파일에 넣지 않는 CID 글꼴)을 쓴다. pdfplumber는 이 글꼴의 글자를 그대로 읽는다.
"""

import random

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

COMPANY = "새봄유통"
FONT = "HYSMyeongJo-Medium"

_SUBJECTS = ["담당 부서는", "해당 업무는", "이번 분기 계획은", "신청서는", "검수 결과는", "관련 규정은", "승인 절차는", "정산 내역은"]
_PREDICATES = [
    "매월 말일까지 제출해야 한다.",
    "팀장 승인 후 처리된다.",
    "별도 양식에 따라 작성한다.",
    "전산 시스템에 등록한 뒤 확인한다.",
    "변경 사항이 있으면 즉시 공유한다.",
    "증빙 서류를 첨부하여 접수한다.",
    "분기별로 점검하고 결과를 기록한다.",
    "처리 기한은 영업일 기준 사흘이다.",
]
_TOPICS = ["재고 관리", "구매 승인", "출장비 정산", "보안 점검", "휴가 신청", "거래처 등록", "반품 처리", "품질 검사", "분기 결산"]


def marker(index):
    return f"마커-{index:04d}"


def paragraph(rng, low=150, high=400):
    """low~high자의 가상 한글 문단. 줄바꿈 없이 공백으로 이은 한 덩어리다."""
    target = rng.randint(low, high)
    sentences, length = [], 0
    while length < target:
        sentence = f"{rng.choice(_TOPICS)} 관련 {rng.choice(_SUBJECTS)} {rng.choice(_PREDICATES)} (규정 {rng.randint(1, 999)}호)"
        sentences.append(sentence)
        length += len(sentence) + 1
    return " ".join(sentences)


def marker_positions(count, k=10):
    """0..count-1에서 처음과 끝을 포함해 균등하게 최대 k개를 고른다."""
    k = min(k, count)
    if k <= 1:
        return [0]
    return sorted({round(i * (count - 1) / (k - 1)) for i in range(k)})


def make_pdf(path, pages, rng=None, markers=10):
    """가상 PDF를 만들고 마커 정답표를 돌려준다.

    쪽마다 문단을 위에서 아래로 쌓는다(글꼴 10pt, 줄 간격 15pt, 문단 사이 14pt를 더 띄운다). 마커 쪽 `markers`개(처음과 끝 포함)에는
    그 쪽 0~2번째 문단 맨 앞에 `마커-0001` 꼴 글자를 심는다. 정답은 {id, page, para, y_mid_top}이고 para는 쪽 안 1부터 순번,
    y_mid_top은 마커가 있는 줄 가운데의 위쪽 기준 높이(pt, pdfplumber `top` 기준)다.
    """
    rng = rng or random.Random(11)
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    width, height = A4
    size, lead, left, bottom = 10, 15, 56, 70
    max_width = width - 2 * left
    sheet = canvas.Canvas(str(path), pagesize=A4)
    marker_pages = {page + 1: number + 1 for number, page in enumerate(marker_positions(pages, markers))}
    truth = []

    def wrap(text):
        lines, current = [], ""
        for word in text.split(" "):
            attempt = f"{current} {word}" if current else word
            if pdfmetrics.stringWidth(attempt, FONT, size) <= max_width:
                current = attempt
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    for page in range(1, pages + 1):
        sheet.setFont(FONT, size)
        y, index = height - 60, 0
        target = rng.randint(0, 2)
        while True:
            text = paragraph(rng)
            marker_id = None
            if page in marker_pages and index == target:
                marker_id = marker(marker_pages[page])
                text = f"{marker_id} {text}"
            lines = wrap(text)
            if index and y - len(lines) * lead - 14 < bottom:
                break
            for number, line in enumerate(lines):
                y -= lead
                sheet.drawString(left, y, line)
                if marker_id and number == 0:
                    truth.append({"id": marker_id, "page": page, "para": index + 1, "y_mid_top": round(height - y - 3.5, 1)})
            y -= 14
            index += 1
        sheet.setFont(FONT, 8)
        sheet.drawString(left, 40, f"{COMPANY} 사내 문서 - {page}쪽")
        sheet.showPage()
    sheet.save()
    assert len(truth) == len(marker_pages)
    return truth


def make_simple_pdf(path, pages):
    """쪽마다 문단 목록을 직접 정한 작은 PDF. pages는 문단 글자 목록의 목록이다(빈 목록은 글자 없는 쪽)."""
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    _, height = A4
    sheet = canvas.Canvas(str(path), pagesize=A4)
    for paragraphs in pages:
        sheet.setFont(FONT, 10)
        y = height - 60
        for text in paragraphs:
            for line in text.split("\n"):
                y -= 15
                sheet.drawString(56, y, line)
            y -= 14
        sheet.showPage()
    sheet.save()


def make_columns_pdf(path, columns, title=None, column_left=(56, 320), column_width=220):
    """다단 쪽 하나짜리 합성 PDF. columns는 단마다 문단 글자 목록이고, 문단은 단 너비에 맞춰 줄바꿈한다.

    title이 있으면 쪽 전체 너비로 맨 위에 한 줄 쓴다. 각 단은 같은 높이(맨 위)에서 시작한다.
    """
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    width, height = A4
    size, lead = 10, 15
    sheet = canvas.Canvas(str(path), pagesize=A4)
    sheet.setFont(FONT, size)
    top = height - 60
    if title:
        sheet.drawString(56, top, title)
        top -= 2 * lead

    def wrap(text):
        lines, current = [], ""
        for word in text.split(" "):
            attempt = f"{current} {word}" if current else word
            if pdfmetrics.stringWidth(attempt, FONT, size) <= column_width:
                current = attempt
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    for left, paragraphs in zip(column_left, columns):
        y = top
        for text in paragraphs:
            for line in wrap(text):
                sheet.drawString(left, y, line)
                y -= lead
            y -= 14
    sheet.showPage()
    sheet.save()
