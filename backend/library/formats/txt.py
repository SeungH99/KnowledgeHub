"""텍스트(.txt) 형식 모듈. 빈 줄로 나눈 문단이 블록이고 위치는 줄 범위 `line`이다(시스템 아키텍처 2.1절)."""

from library.formats.blocks import Block, read_text, render_blocks, split_lines


def parse(path):
    """줄 번호는 1부터다. 공백뿐인 줄은 빈 줄이고, 블록 글자는 줄마다 앞뒤 공백을 자르고 \\n으로 잇는다."""
    blocks = []
    start = None
    lines = []
    for number, raw_line in enumerate(split_lines(read_text(path)), 1):
        stripped = raw_line.strip()
        if stripped:
            if start is None:
                start = number
            lines.append(stripped)
        elif lines:
            blocks.append(Block("\n".join(lines), {"kind": "line", "start": start, "end": number - 1}))
            start, lines = None, []
    if lines:
        # 마지막 줄 번호는 마지막 비어 있지 않은 줄이다(끝의 빈 줄은 문단에 넣지 않는다).
        blocks.append(Block("\n".join(lines), {"kind": "line", "start": start, "end": start + len(lines) - 1}))
    return blocks


def to_html(blocks):
    return render_blocks(blocks)
