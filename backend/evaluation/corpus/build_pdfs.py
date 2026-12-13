"""시드 코퍼스의 PDF를 만든다: `python -m evaluation.corpus.build_pdfs` (개발 의존성 reportlab이 필요하다).

같은 입력은 같은 바이트를 낸다(`invariant=1`로 생성 시각과 문서 ID를 고정). 글꼴은 ReportLab 내장 CJK 글꼴(HYSMyeongJo-Medium, 파일에 넣지 않는 CID 글꼴)이라
저장소에 글꼴 파일이 없다. 문단 사이는 줄 간격보다 넓게 띄워 파서(`library/formats/pdf.py`)가 문단으로 묶게 한다.
"""

import sys
from pathlib import Path

from evaluation.corpus.pdf_sources import PDF_SOURCES

FILES = Path(__file__).resolve().parent / "files"
FONT = "HYSMyeongJo-Medium"
SIZE, LEAD, GAP, LEFT, TOP = 10, 15, 20, 56, 60
# 줄 길이를 좁혀 문단 대부분이 여러 줄이 되게 한다(파서는 쪽 안 줄 간격의 중앙값을 문단 경계의 기준으로 쓴다. 한 줄짜리 문단뿐이면 중앙값이 문단 간격이 된다).
TEXT_WIDTH = 160


def _wrap(text, max_width, string_width):
    lines, current = [], ""
    for word in text.split(" "):
        attempt = f"{current} {word}" if current else word
        if string_width(attempt, FONT, SIZE) <= max_width:
            current = attempt
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def build(key, pages, directory=FILES):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    width, height = A4
    path = Path(directory) / f"{key}.pdf"
    sheet = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    for paragraphs in pages:
        sheet.setFont(FONT, SIZE)
        y = height - TOP
        for text in paragraphs:
            for line in _wrap(text, TEXT_WIDTH, pdfmetrics.stringWidth):
                y -= LEAD
                sheet.drawString(LEFT, y, line)
            y -= GAP
        sheet.showPage()
    sheet.save()
    return path


def main():
    FILES.mkdir(parents=True, exist_ok=True)
    for key, pages in PDF_SOURCES.items():
        print(build(key, pages))


if __name__ == "__main__":
    sys.exit(main())
