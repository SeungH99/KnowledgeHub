"""위치 정합 검사(확장 D42, 시스템 아키텍처 3.5·5.3절): 파싱한 locator 집합 = 저장 HTML의 data-loc 집합.

색인 작업은 `to_html()`과 정화 뒤 이 함수를 부르고, 어긋나면 작업이 실패 코드 `LOCATOR_MISMATCH`로 끝난다.
앵커는 블록마다 유일해야 하므로(인용이 가리킬 곳이 하나여야 한다) 같은 위치가 두 번 나오는 것도 어긋남이다.
"""

from collections import Counter
from html.parser import HTMLParser

from library.formats import locator
from library.formats.errors import JobFailure

CODE = "LOCATOR_MISMATCH"


class LocatorMismatch(JobFailure):
    """파싱 locator 집합과 저장 HTML의 data-loc 집합이 다르다. 작업 실패 코드는 `code`다."""

    code = CODE
    next_action = "CONTACT_OPERATOR"

    def __init__(self, missing, extra, invalid, duplicated):
        self.missing = missing  # 블록에는 있는데 HTML에 없는 앵커
        self.extra = extra  # HTML에는 있는데 블록에 없는 앵커
        self.invalid = invalid  # 읽을 수 없거나 모양이 틀린 data-loc 값
        self.duplicated = duplicated  # 두 번 이상 나온 앵커
        super().__init__(
            f"{CODE}: 없음 {len(missing)}, 넘침 {len(extra)}, 읽을 수 없음 {len(invalid)}, 중복 {len(duplicated)}"
        )


class _AnchorCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "data-loc":
                self.values.append(value if value is not None else "")

    handle_startendtag = handle_starttag


def html_anchors(html):
    """HTML의 모든 data-loc 값(앵커 문자열 그대로)을 문서 순서로 돌려준다."""
    collector = _AnchorCollector()
    collector.feed(html)
    collector.close()
    return collector.values


def _normalize(values):
    """읽을 수 있는 앵커는 정렬된 표준 문자열로 바꾸고, 못 읽는 것은 따로 모은다."""
    normalized, invalid = [], []
    for value in values:
        try:
            normalized.append(locator.anchor(locator.parse_anchor(value)))
        except locator.InvalidLocator:
            invalid.append(value)
    return normalized, invalid


def check_locators_match(blocks, html):
    """블록 locator 집합과 HTML data-loc 집합이 같으면 조용히 돌아오고, 아니면 LocatorMismatch를 던진다."""
    expected = [locator.anchor(block.locator) for block in blocks]
    found, invalid = _normalize(html_anchors(html))

    expected_counts, found_counts = Counter(expected), Counter(found)
    duplicated = sorted({a for a, n in expected_counts.items() if n > 1} | {a for a, n in found_counts.items() if n > 1})
    missing = sorted(expected_counts.keys() - found_counts.keys())
    extra = sorted(found_counts.keys() - expected_counts.keys())
    if missing or extra or invalid or duplicated:
        raise LocatorMismatch(missing, extra, invalid, duplicated)
