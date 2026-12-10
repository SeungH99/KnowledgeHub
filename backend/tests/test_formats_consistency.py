"""LOCATOR_MISMATCH 검사(확장 D42, 시스템 아키텍처 5.3절): 파싱 locator 집합 = 저장 HTML의 data-loc 집합. 어긋나면 작업 실패."""

import html

import pytest

from library.formats import consistency, errors, locator, sanitize
from library.formats.blocks import Block


def line(start, end=None):
    return {"kind": "line", "start": start, "end": end or start}


def element(loc, text="글", tag="p"):
    return f'<{tag} data-loc="{html.escape(locator.anchor(loc), quote=True)}">{text}</{tag}>'


BLOCKS = [Block("가", line(1)), Block("나", line(3, 4)), Block("다", line(6))]
GOOD_HTML = "".join(element(b.locator, b.text) for b in BLOCKS)


def test_matching_html_passes():
    consistency.check_locators_match(BLOCKS, GOOD_HTML)


def test_order_in_html_does_not_matter():
    consistency.check_locators_match(BLOCKS, "".join(reversed([element(b.locator) for b in BLOCKS])))


def test_attribute_key_order_in_the_locator_does_not_matter():
    reordered = '<p data-loc="{&quot;start&quot;:1,&quot;kind&quot;:&quot;line&quot;,&quot;end&quot;:1}">가</p>'

    consistency.check_locators_match([Block("가", line(1))], reordered)


def test_a_block_missing_from_the_html_fails_and_names_it():
    html_without_second = element(BLOCKS[0].locator) + element(BLOCKS[2].locator)

    with pytest.raises(consistency.LocatorMismatch) as caught:
        consistency.check_locators_match(BLOCKS, html_without_second)

    assert caught.value.code == "LOCATOR_MISMATCH"
    assert [locator.parse_anchor(a) for a in caught.value.missing] == [BLOCKS[1].locator]
    assert caught.value.extra == []


def test_an_extra_anchor_in_the_html_fails():
    with pytest.raises(consistency.LocatorMismatch) as caught:
        consistency.check_locators_match(BLOCKS, GOOD_HTML + element(line(9)))

    assert [locator.parse_anchor(a) for a in caught.value.extra] == [line(9)]


def test_a_changed_anchor_fails():
    changed = GOOD_HTML.replace(html.escape(locator.anchor(line(6)), quote=True), html.escape(locator.anchor(line(7)), quote=True))

    with pytest.raises(consistency.LocatorMismatch):
        consistency.check_locators_match(BLOCKS, changed)


def test_an_unreadable_or_invalid_anchor_fails():
    for bad in ("not json", '{"kind":"paragraph"}', "", '{"kind":"line","start":0,"end":1}'):
        broken = GOOD_HTML + f'<p data-loc="{html.escape(bad, quote=True)}">x</p>'
        with pytest.raises(consistency.LocatorMismatch):
            consistency.check_locators_match(BLOCKS, broken)


def test_two_blocks_with_the_same_locator_fail_because_the_anchor_is_not_unique():
    duplicated = [Block("가", line(1)), Block("나", line(1))]
    page = "".join(element(b.locator) for b in duplicated)

    with pytest.raises(consistency.LocatorMismatch):
        consistency.check_locators_match(duplicated, page)


def test_the_same_anchor_twice_in_the_html_fails():
    with pytest.raises(consistency.LocatorMismatch):
        consistency.check_locators_match(BLOCKS, GOOD_HTML + element(BLOCKS[0].locator))


def test_empty_blocks_and_html_without_anchors_match():
    consistency.check_locators_match([], "")
    consistency.check_locators_match([], "<p>앵커 없음</p>")


def test_blocks_but_html_without_any_anchor_fail():
    with pytest.raises(consistency.LocatorMismatch):
        consistency.check_locators_match(BLOCKS, "<p>가</p><p>나</p><p>다</p>")


def test_a_sanitizer_that_dropped_data_loc_is_caught():
    # 허용 목록에서 data-loc을 빼는 실수를 이 검사가 잡는다는 것을 보인다.
    stripped = __import__("nh3").clean(GOOD_HTML, tags=set(sanitize.ALLOWED_TAGS), attributes={})

    with pytest.raises(consistency.LocatorMismatch):
        consistency.check_locators_match(BLOCKS, stripped)


def test_the_sanitized_output_of_the_real_allow_list_matches():
    consistency.check_locators_match(BLOCKS, sanitize.sanitize_html(GOOD_HTML))


def test_locator_mismatch_is_a_job_failure_that_asks_the_operator():
    with pytest.raises(errors.JobFailure) as caught:
        consistency.check_locators_match(BLOCKS, "")

    assert caught.value.code == "LOCATOR_MISMATCH"
    assert caught.value.next_action == "CONTACT_OPERATOR"
