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


# UTF-8로 읽을 수 없는 바이트가 ASCII 밖 바이트의 이 비율 이하이면 UTF-8 파일에 깨진 바이트가 몇 개 섞인 것으로 본다.
# 순수 CP949 한글은 거의 전부 UTF-8로 읽히지 않으므로(비율 0.5 이상) 갈린다.
MAX_UTF8_DAMAGE_RATIO = 0.05


def decode_text(raw):
    """텍스트 파일 바이트를 글자로 읽는다.

    1. UTF-8 BOM이 있으면 UTF-8이다(깨진 바이트는 U+FFFD로 바꾼다).
    2. 엄격한 UTF-8로 읽히면 UTF-8이다.
    3. 아니면 UTF-8로 읽을 수 없는 글자(U+FFFD) 수가 ASCII 밖 바이트 수의 MAX_UTF8_DAMAGE_RATIO 이하일 때 UTF-8이고
       깨진 바이트만 U+FFFD로 바꾼다(UTF-8 파일에 바이트 하나가 깨졌다고 파일 전체를 CP949로 읽으면 한글이 모두 깨진다).
    4. 그 밖은 CP949이고 CP949로도 안 읽히는 바이트는 U+FFFD로 바꾼다.
    """
    if raw.startswith(codecs.BOM_UTF8):
        return raw[len(codecs.BOM_UTF8) :].decode("utf-8", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    lenient = raw.decode("utf-8", errors="replace")
    non_ascii_bytes = sum(1 for byte in raw if byte >= 0x80)
    if lenient.count("�") <= non_ascii_bytes * MAX_UTF8_DAMAGE_RATIO:
        return lenient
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
