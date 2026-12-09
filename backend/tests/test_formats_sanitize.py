"""정화 허용 목록(nh3, 시스템 아키텍처 3.5절, API 명세서 5절). 가상 악성 입력으로 스크립트와 이벤트 속성이 사라지는지 본다."""

import re
from html.parser import HTMLParser

import pytest

from library.formats import locator, sanitize

LOC = locator.anchor({"kind": "line", "start": 1, "end": 2})


class Collector(HTMLParser):
    """정화 결과를 다시 읽어 태그와 속성을 모은다."""

    def __init__(self):
        super().__init__()
        self.tags = []
        self.attrs = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.extend((tag, name, value) for name, value in attrs)


def parsed(html):
    collector = Collector()
    collector.feed(html)
    return collector


def test_allowed_structure_survives():
    html = (
        "<h1>제목</h1><p>문단 <strong>강조</strong> <em>기울임</em> <code>코드</code><br>줄바꿈</p>"
        "<ul><li>하나</li></ul><ol><li>둘</li></ol><pre>pre</pre>"
        "<table><thead><tr><th>머리</th></tr></thead><tbody><tr><td>칸</td></tr></tbody></table>"
    )

    assert sanitize.sanitize_html(html) == html.replace("<br>", "<br>")


def test_data_loc_survives_on_every_allowed_element():
    html = f'<h2 data-loc="{LOC.replace(chr(34), "&quot;")}">제목</h2>'

    clean = sanitize.sanitize_html(html)

    assert [value for _, name, value in parsed(clean).attrs if name == "data-loc"] == [LOC]


def test_script_element_and_its_content_are_removed():
    clean = sanitize.sanitize_html("<p>앞</p><script>alert('x')</script><p>뒤</p>")

    assert "script" not in clean and "alert" not in clean
    assert "앞" in clean and "뒤" in clean


@pytest.mark.parametrize(
    "attribute",
    ["onclick", "onerror", "onload", "onmouseover", "onfocus", "onanimationstart", "ONCLICK"],
)
def test_event_handler_attributes_are_removed(attribute):
    clean = sanitize.sanitize_html(f'<p {attribute}="alert(1)" data-loc="a">글</p>')

    assert attribute.lower() not in clean.lower()
    assert "alert" not in clean


def test_style_class_id_and_other_data_attributes_are_removed():
    clean = sanitize.sanitize_html('<p style="color:red" class="c" id="i" data-other="o" data-loc="a">글</p>')

    assert clean == '<p data-loc="a">글</p>'


@pytest.mark.parametrize(
    "markup",
    [
        '<iframe src="https://evil.example.test">안</iframe>',
        '<img src="x" onerror="alert(1)">',
        '<form action="/x"><input name="a"><button>b</button></form>',
        '<object data="x"></object><embed src="x">',
        "<svg onload=alert(1)><circle/></svg>",
        "<style>p{color:red}</style>",
        '<link rel="stylesheet" href="x"><meta http-equiv="refresh" content="0">',
        '<base href="https://evil.example.test/">',
    ],
)
def test_forbidden_elements_are_removed(markup):
    tags = parsed(sanitize.sanitize_html(f"<p>글</p>{markup}")).tags

    assert set(tags) <= set(sanitize.ALLOWED_TAGS)
    assert not {"iframe", "img", "form", "input", "button", "object", "embed", "svg", "style", "link", "meta", "base"} & set(tags)


def test_iframe_and_style_content_are_dropped_not_shown_as_text():
    clean = sanitize.sanitize_html("<iframe>숨은 내용</iframe><style>p{}</style><p>글</p>")

    assert "숨은 내용" not in clean and "p{}" not in clean


@pytest.mark.parametrize(
    "href",
    ["javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "data:text/html,x", "vbscript:x", "file:///etc/passwd",
     "ftp://x.example.test/a", "/relative/path", "//evil.example.test/", "#fragment", "relative.html"],
)
def test_links_with_other_schemes_or_relative_targets_lose_their_href(href):
    clean = sanitize.sanitize_html(f'<a href="{href}">링크</a>')

    assert "href" not in clean
    assert "링크" in clean


@pytest.mark.parametrize("href", ["http://ex.example.test/a", "https://ex.example.test/a?b=1&c=2", "mailto:a@ex.example.test"])
def test_http_https_and_mailto_links_stay_and_open_safely(href):
    clean = sanitize.sanitize_html(f'<a href="{href}">링크</a>')
    [(tag, _, value)] = [a for a in parsed(clean).attrs if a[1] == "href"]

    assert tag == "a"
    assert value == href
    attrs = {name: value for _, name, value in parsed(clean).attrs}
    assert attrs["target"] == "_blank"
    assert attrs["rel"] == "noopener noreferrer"


def test_author_supplied_target_and_rel_cannot_weaken_link_attributes():
    clean = sanitize.sanitize_html('<a href="https://ex.example.test" target="_self" rel="opener">링크</a>')
    attrs = {name: value for _, name, value in parsed(clean).attrs}

    assert attrs["target"] == "_blank"
    assert attrs["rel"] == "noopener noreferrer"


def test_comments_are_removed():
    assert "<!--" not in sanitize.sanitize_html("<p>글<!-- 숨은 --></p>")


def test_a_combined_hostile_page_leaves_no_executable_surface():
    hostile = (
        '<p onclick="steal()" style="x" data-loc="a">글</p><script src="https://evil.example.test/x.js"></script>'
        '<a href="javascript:steal()" onmouseover="steal()">링크</a><img src=x onerror=steal()>'
        '<iframe srcdoc="<script>steal()</script>"></iframe><svg/onload=steal()><math><mtext><script>steal()</script>'
    )

    clean = sanitize.sanitize_html(hostile)

    assert "steal" not in clean
    assert not re.search(r"<\s*(script|iframe|img|svg|math)", clean, re.I)
    assert not re.search(r"\son[a-z]+\s*=", clean, re.I)
