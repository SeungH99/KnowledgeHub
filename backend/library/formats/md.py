"""마크다운(.md) 형식 모듈(markdown-it-py, commonmark + table). 최상위 블록이 정규 블록이다.

위치는 `heading` {path, para}다. path는 그 블록이 든 절의 제목 경로(제목 블록은 자기 자신 포함)이고, para는 같은 path 아래 블록의
1부터 순번이다(제목 블록도 센다). 같은 제목 경로가 문서에 두 번 나오면 순번을 이어 세므로 위치는 항상 유일하다.
글은 인라인 서식을 벗긴 평문이다(목록은 항목마다, 표는 행마다 한 줄). 원문 HTML 블록은 해석하지 않고 글자로 둔다.
"""

from markdown_it import MarkdownIt

from library.formats.blocks import Block, read_text, render_blocks


def _inline_text(token):
    parts = []
    for child in token.children or []:
        if child.type in ("text", "code_inline"):
            parts.append(child.content)
        elif child.type in ("softbreak", "hardbreak", "html_inline"):
            # 인라인 HTML 태그(<br>, <b> 등)는 글자로 남기지 않고 낱말 사이를 띄운다(승인<br>반려가 승인반려로 붙지 않게).
            parts.append(" ")
        elif child.type == "image":
            parts.append(child.content)
    return " ".join("".join(parts).split())


def _lines_of(span):
    """목록·인용문의 인라인과 코드 블록 줄마다 한 줄, 원문 HTML 블록은 글자 한 줄. 표는 행마다 한 줄(칸은 ` | `로 잇는다)."""
    lines, row = [], None
    for token in span:
        if token.type == "tr_open":
            row = []
        elif token.type == "tr_close":
            lines.append(" | ".join(row))
            row = None
        elif token.type == "inline":
            text = _inline_text(token)
            if row is not None:
                row.append(text)
            elif text:
                lines.append(text)
        elif row is None and token.type in ("fence", "code_block"):
            lines.extend(line for line in token.content.strip("\n").split("\n") if line.strip())
        elif row is None and token.type == "html_block":
            text = " ".join(token.content.split())
            if text:
                lines.append(text)
    return "\n".join(line for line in lines if line.strip(" |"))


def _top_level_spans(tokens):
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.nesting == 1:
            end = index + 1
            while not (tokens[end].level == token.level and tokens[end].nesting == -1):
                end += 1
            yield tokens[index : end + 1]
            index = end + 1
        else:
            yield [token]
            index += 1


def parse(path):
    tokens = MarkdownIt("commonmark").enable("table").parse(read_text(path))
    blocks = []
    sections = []  # (제목 수준, 제목) 스택
    counters = {}  # 제목 경로 -> 지금까지 센 블록 수

    def add(text, tag):
        key = tuple(title for _, title in sections)
        counters[key] = counters.get(key, 0) + 1
        blocks.append(Block(text, {"kind": "heading", "path": list(key), "para": counters[key]}, tag))

    for span in _top_level_spans(tokens):
        first = span[0]
        if first.type == "heading_open":
            text = _inline_text(span[1])
            if not text:
                continue
            level = int(first.tag[1])
            while sections and sections[-1][0] >= level:
                sections.pop()
            sections.append((level, text))
            add(text, first.tag)
        elif first.type == "paragraph_open":
            text = _inline_text(span[1])
            if text:
                add(text, "p")
        elif first.type in ("fence", "code_block"):
            text = first.content.strip("\n")
            if text.strip():
                add(text, "pre")
        elif first.type == "html_block":
            text = " ".join(first.content.split())
            if text:
                add(text, "p")
        elif first.nesting == 1:  # 목록, 인용문, 표
            text = _lines_of(span)
            if text:
                add(text, "p")
        # hr 등 글자가 없는 블록은 건너뛴다.
    return blocks


def to_html(blocks):
    return render_blocks(blocks)
