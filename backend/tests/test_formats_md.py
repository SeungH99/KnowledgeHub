"""마크다운 형식 모듈(library/formats/md.py). 최상위 블록이 정규 블록이고 위치는 제목 경로 + 문단 순번(heading)이다."""

import pytest

from library.formats import consistency, locator, md, sanitize
from library.formats.blocks import Block

DOCUMENT = """서문 문단입니다.

# 1. 구매 승인

승인 절차를 **굵게** 설명하고 `코드` 와 [링크](https://example.test/a) 를 둔다.
같은 문단의 둘째 줄.

## 1.1 승인 한도

- 항목 하나
- 항목 둘

| 구분 | 한도 |
| --- | --- |
| 팀장 | 100 |

```
x = 1
y = 2
```

# 2. 보관

보관 문단.
"""


def parse_text(tmp_path, text, encoding="utf-8"):
    path = tmp_path / "문서.md"
    path.write_bytes(text.encode(encoding))
    return md.parse(path)


def heading(path, para):
    return {"kind": "heading", "path": path, "para": para}


def summary(blocks):
    return [(b.tag, b.text, b.locator["path"], b.locator["para"]) for b in blocks]


def test_blocks_follow_the_document_with_section_paths_and_paragraph_numbers(tmp_path):
    blocks = parse_text(tmp_path, DOCUMENT)

    assert summary(blocks) == [
        ("p", "서문 문단입니다.", [], 1),
        ("h1", "1. 구매 승인", ["1. 구매 승인"], 1),
        ("p", "승인 절차를 굵게 설명하고 코드 와 링크 를 둔다. 같은 문단의 둘째 줄.", ["1. 구매 승인"], 2),
        ("h2", "1.1 승인 한도", ["1. 구매 승인", "1.1 승인 한도"], 1),
        ("p", "항목 하나\n항목 둘", ["1. 구매 승인", "1.1 승인 한도"], 2),
        ("p", "구분 | 한도\n팀장 | 100", ["1. 구매 승인", "1.1 승인 한도"], 3),
        ("pre", "x = 1\ny = 2", ["1. 구매 승인", "1.1 승인 한도"], 4),
        ("h1", "2. 보관", ["2. 보관"], 1),
        ("p", "보관 문단.", ["2. 보관"], 2),
    ]


def test_every_locator_is_a_valid_heading_locator_and_anchors_are_unique(tmp_path):
    blocks = parse_text(tmp_path, DOCUMENT)

    for block in blocks:
        locator.validate_locator(block.locator)
        assert block.locator["kind"] == "heading"
    assert len({locator.anchor(b.locator) for b in blocks}) == len(blocks)


def test_a_deeper_heading_after_a_shallower_one_nests_and_a_same_level_heading_replaces(tmp_path):
    blocks = parse_text(tmp_path, "# 가\n\n### 나\n\n본문\n\n### 다\n\n본문2\n\n## 라\n\n본문3\n")

    assert [(b.locator["path"], b.locator["para"]) for b in blocks if b.tag == "p"] == [
        (["가", "나"], 2),
        (["가", "다"], 2),
        (["가", "라"], 2),
    ]


def test_repeated_identical_section_paths_keep_counting_so_locators_stay_unique(tmp_path):
    blocks = parse_text(tmp_path, "# 같은 제목\n\n첫째\n\n# 같은 제목\n\n둘째\n")

    paras = [b.locator["para"] for b in blocks]
    assert paras == [1, 2, 3, 4]
    assert len({locator.anchor(b.locator) for b in blocks}) == 4


def test_setext_headings_are_headings(tmp_path):
    blocks = parse_text(tmp_path, "큰 제목\n=======\n\n본문\n")

    assert summary(blocks) == [("h1", "큰 제목", ["큰 제목"], 1), ("p", "본문", ["큰 제목"], 2)]


def test_inline_markup_is_reduced_to_plain_text(tmp_path):
    blocks = parse_text(tmp_path, "*기울임* **굵게** ~~취소~~ `코드` ![그림 설명](x.png) [링크 글자](https://example.test)\n")

    assert blocks[0].text == "기울임 굵게 ~~취소~~ 코드 그림 설명 링크 글자"


def test_blockquote_text_is_kept_and_horizontal_rules_are_skipped(tmp_path):
    blocks = parse_text(tmp_path, "> 인용문\n\n---\n\n뒤\n")

    assert [b.text for b in blocks] == ["인용문", "뒤"]


def test_empty_headings_and_empty_code_blocks_produce_no_block(tmp_path):
    blocks = parse_text(tmp_path, "#\n\n본문\n\n```\n```\n")

    assert [(b.tag, b.text) for b in blocks] == [("p", "본문")]
    assert blocks[0].locator == heading([], 1)


def test_raw_html_blocks_stay_as_text_and_are_never_interpreted(tmp_path):
    blocks = parse_text(tmp_path, "<script>alert(1)</script>\n\n문단 <img src=x onerror=alert(1)> 끝\n")

    html = md.to_html(blocks)

    assert "<script>" not in html and "<img" not in html
    assert "&lt;script&gt;" in html


def test_crlf_and_cp949_documents_are_read(tmp_path):
    crlf = parse_text(tmp_path, DOCUMENT.replace("\n", "\r\n"))
    cp949 = parse_text(tmp_path, "# 제목\n\n한글 본문\n", encoding="cp949")

    assert summary(crlf) == summary(parse_text(tmp_path, DOCUMENT))
    assert [b.text for b in cp949] == ["제목", "한글 본문"]


def test_empty_document_has_no_blocks(tmp_path):
    assert parse_text(tmp_path, "") == []
    assert parse_text(tmp_path, "\n\n") == []


def test_to_html_uses_heading_elements_and_pre_with_data_loc(tmp_path):
    blocks = parse_text(tmp_path, DOCUMENT)

    html = md.to_html(blocks)

    assert html.count("data-loc=") == len(blocks)
    assert "<h1 data-loc=" in html and "<h2 data-loc=" in html and "<pre data-loc=" in html


def test_parse_then_to_html_then_sanitize_keeps_every_locator(tmp_path):
    blocks = parse_text(tmp_path, DOCUMENT)

    consistency.check_locators_match(blocks, sanitize.sanitize_html(md.to_html(blocks)))


@pytest.mark.parametrize("size", [3, 40])
def test_many_sections_still_have_unique_anchors(tmp_path, size):
    text = "".join(f"# 절 {i}\n\n문단 {i}\n\n" for i in range(size))
    blocks = parse_text(tmp_path, text)

    assert len(blocks) == 2 * size
    assert len({locator.anchor(b.locator) for b in blocks}) == 2 * size
    assert isinstance(blocks[0], Block)


def test_fenced_code_inside_a_list_item_keeps_its_lines(tmp_path):
    blocks = parse_text(tmp_path, "- 항목\n\n  ```\n  x = 1\n  y = 2\n  ```\n\n- 둘째\n")

    assert [b.text for b in blocks] == ["항목\nx = 1\ny = 2\n둘째"]


def test_code_inside_a_blockquote_keeps_its_lines(tmp_path):
    fenced = parse_text(tmp_path, "> 설명\n>\n> ```\n> z = 3\n> ```\n")
    indented = parse_text(tmp_path, ">     들여쓴 코드\n")

    assert [b.text for b in fenced] == ["설명\nz = 3"]
    assert [b.text for b in indented] == ["들여쓴 코드"]


def test_html_block_inside_a_quote_or_list_is_plain_text_never_interpreted(tmp_path):
    quoted = parse_text(tmp_path, "> <div onclick=\"x()\">인용 속 HTML</div>\n")
    listed = parse_text(tmp_path, "- 항목\n\n  <script>alert(1)</script>\n")

    assert quoted[0].text == '<div onclick="x()">인용 속 HTML</div>'
    assert "<script>alert(1)</script>" in listed[0].text
    html = md.to_html(quoted + listed)
    assert "<script" not in html and "<div" not in html


def test_inline_html_tags_separate_words_instead_of_joining_them(tmp_path):
    blocks = parse_text(tmp_path, "승인<br>반려 그리고 <b>굵게</b> 끝\n")

    assert blocks[0].text == "승인 반려 그리고 굵게 끝"
