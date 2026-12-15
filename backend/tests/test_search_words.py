"""키워드 낱말 정규화(이슈 43): 한글 낱말의 조사·어미를 접미사 규칙으로 떼고 질문 낱말(불용어)을 뺀다. 예문은 모두 가상이고 평가셋 질문이 아니다."""

import pytest

from search import hybrid, words


def keywords(query):
    return hybrid.keywords(query)


# --- 조사 ---


@pytest.mark.parametrize(
    "token, stem",
    [
        ("영수증을", "영수증"),
        ("승인은", "승인"),
        ("휴가를", "휴가"),
        ("회의실에서", "회의실"),
        ("회의실에서는", "회의실"),
        ("부서장에게", "부서장"),
        ("택배로", "택배"),
        ("택배로는", "택배"),
        ("정산까지", "정산"),
        ("정산부터", "정산"),
        ("구매팀장이", "구매팀장"),
        ("영수증과", "영수증"),
        ("영수증이나", "영수증"),
    ],
)
def test_a_particle_is_stripped_from_a_hangul_word(token, stem):
    assert words.normalize(token) == stem


@pytest.mark.parametrize("token", ["마을", "가을", "이사", "회의", "휴가", "한도", "정도", "속도", "제도", "대한", "권한", "하나"])
def test_a_noun_that_ends_in_a_particle_syllable_is_left_alone_when_the_stem_would_be_one_syllable(token):
    assert words.normalize(token) == token


@pytest.mark.parametrize("token, stem", [("마을을", "마을"), ("가을에는", "가을"), ("이사를", "이사"), ("회의가", "회의"), ("회의에서", "회의")])
def test_such_a_noun_is_still_found_when_it_carries_a_real_particle(token, stem):
    assert words.normalize(token) == stem


def test_only_one_suffix_is_stripped_so_a_noun_ending_in_a_particle_syllable_keeps_its_ending():
    assert words.normalize("고양이는") == "고양이"


# --- 어미 ---


@pytest.mark.parametrize(
    "token, stem",
    [
        ("정산하려면", "정산"),
        ("제출해야", "제출"),
        ("신청하면", "신청"),
        ("확인할", "확인"),
        ("확인한", "확인"),
        ("접수합니다", "접수"),
        ("예약해", "예약"),
        ("검토하고", "검토"),
        ("승인받으려면", "승인받"),
    ],
)
def test_a_verb_ending_is_stripped_from_a_hangul_word(token, stem):
    assert words.normalize(token) == stem


# --- 건드리지 않는 낱말 ---


@pytest.mark.parametrize("token", ["PO", "VPN", "1234", "500만원", "A등급을", "KH03", "abc을"])
def test_latin_digit_and_mixed_tokens_such_as_codes_are_left_alone(token):
    assert words.normalize(token) == token


# --- 불용어 ---


@pytest.mark.parametrize("word", ["어떻게", "어떤", "어느", "언제", "누구", "얼마", "얼마나", "며칠", "무엇", "왜", "하나요", "되나요", "있나요", "인가요", "해야", "있는"])
def test_question_words_and_light_verb_forms_are_stop_words(word):
    assert words.is_stop(word)


@pytest.mark.parametrize("word", ["구매", "승인", "한도", "마을", "가을", "이사", "회의", "출장", "정산", "휴가", "PO", "1234"])
def test_content_words_are_not_stop_words(word):
    assert not words.is_stop(word)


# --- 질의 전체 ---


def test_a_question_keeps_its_content_words_with_endings_removed_and_drops_question_words():
    assert keywords("출장 경비를 정산하려면 영수증을 제출해야 하나요?") == ["출장", "경비", "정산", "영수증", "제출"]
    assert keywords("휴가를 신청하면 승인은 누가 하나요?") == ["휴가", "신청", "승인"]


def test_stems_are_deduplicated_after_stripping_and_keep_the_first_position():
    assert keywords("영수증을 영수증은 정산을 영수증이") == ["영수증", "정산"]


def test_codes_numbers_and_english_words_survive_in_a_mixed_query():
    assert keywords("PO-1234 승인 한도 500만원 초과 VPN") == ["PO", "1234", "승인", "한도", "500만원", "초과", "VPN"]


def test_a_noun_that_looks_like_it_has_a_particle_is_not_cut_in_a_sentence():
    assert keywords("마을 행사와 가을 이사 일정을 회의에서 확인할 수 있나요?") == ["마을", "행사", "가을", "이사", "일정", "회의", "확인"]


def test_the_keyword_cap_counts_words_after_normalisation_and_stop_word_removal():
    nouns = ["구매", "승인", "한도", "출장", "정산", "영수증", "휴가", "결재", "견적", "발주"]

    result = keywords("어떻게 하나요 " + " ".join(f"{noun}의" for noun in nouns))

    assert result == nouns[:8]


def test_a_one_syllable_word_is_dropped_when_a_longer_word_exists_but_kept_when_alone():
    assert keywords("책 구매") == ["구매"]
    assert keywords("책") == ["책"]


def test_a_query_made_only_of_stop_words_has_no_keywords():
    assert keywords("어떻게 되나요?") == []
    assert keywords("") == [] and keywords("?!") == []
