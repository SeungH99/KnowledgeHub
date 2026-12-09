"""정규 블록: 모든 형식 모듈의 `parse()`가 내는 위치가 붙은 글 조각(시스템 아키텍처 2.1절, 5.3절).

`to_html()`은 이 블록 목록만 그리고 블록마다 `data-loc` 앵커를 붙인다(확장 D42). 청킹과 `ChunkBlock`도 같은 블록에서 나온다.
"""

import codecs
import html
import re
from dataclasses import dataclass

from library.formats import locator

# to_html이 그릴 수 있는 요소. 정화 허용 목록(sanitize.py)에 있는 것만이다.
BLOCK_TAGS = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "pre")


@dataclass(frozen=True)
class Block:
    text: str
    locator: dict
    tag: str = "p"

    def __post_init__(self):
        if not self.text:
            raise ValueError("블록 글자는 비어 있을 수 없습니다.")
        if self.tag not in BLOCK_TAGS:
            raise ValueError(f"그릴 수 없는 요소입니다: {self.tag!r}")
        locator.validate_locator(self.locator)


_LINE_BREAK = re.compile(r"\r\n|\r|\n")


def split_lines(text):
    """줄 번호가 편집기와 같도록 \\r\\n, \\r, \\n만 줄 끝으로 본다(\\x0b, \\u2028 등은 줄 끝이 아니다)."""
    return _LINE_BREAK.split(text)


def decode_text(raw):
    """UTF-8(BOM 허용)을 먼저 읽고, 안 되면 CP949로 읽는다(0단계 스파이크와 같다). CP949도 안 되면 깨진 글자를 바꿔 넣는다."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return codecs.decode(raw, "cp949")
        except UnicodeDecodeError:
            return raw.decode("cp949", errors="replace")


def read_text(path):
    with open(path, "rb") as handle:
        return decode_text(handle.read())


def render_blocks(blocks):
    """블록마다 요소 하나와 data-loc 앵커를 그린다. 글자는 모두 이스케이프하고 줄바꿈은 <br>(pre는 그대로)다."""
    parts = []
    for block in blocks:
        attribute = html.escape(locator.anchor(block.locator), quote=True)
        text = html.escape(block.text, quote=False)
        if block.tag != "pre":
            text = text.replace("\n", "<br>")
        parts.append(f'<{block.tag} data-loc="{attribute}">{text}</{block.tag}>')
    return "".join(parts)
