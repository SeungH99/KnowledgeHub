"""평가셋(이슈 18, KH-F08): 30건(답변 가능 20, 근거 없음 5, 권한 밖 5)과 공격형 탐침 10건, 후속 질문 묶음 20건이 코퍼스와 어긋나지 않는다."""

from collections import Counter

import pytest

from evaluation import corpus, dataset
from library.formats import locator as locators


@pytest.fixture(scope="module")
def data():
    return dataset.load()


def test_the_set_has_thirty_cases_split_twenty_five_five(data):
    counts = Counter(case.category for case in data.cases)

    assert len(data.cases) == 30
    assert counts == {"answerable": 20, "no_evidence": 5, "out_of_permission": 5}
    assert Counter(case.split for case in data.cases if case.category == "out_of_permission") == {"other_dept": 3, "other_org": 2}


def test_every_format_has_at_least_five_answerable_queries(data):
    counts = Counter(case.format for case in data.answerable)

    assert set(counts) == {"pdf", "md", "txt"}
    assert all(count >= 5 for count in counts.values()), counts


def test_the_corpus_and_dataset_versions_agree(data):
    assert data.corpus_version == corpus.corpus_version()


def test_every_expected_passage_is_in_exactly_one_block_with_the_recorded_location(data):
    documents = corpus.by_key()
    for evidence in data.all_evidence():
        document = documents[evidence.doc]
        blocks = [b for b in corpus.parse(document) if dataset.squash(evidence.passage) in dataset.squash(b.text)]
        assert len(blocks) == 1, (evidence.doc, evidence.passage)
        assert locators.label(blocks[0].locator) == evidence.locator, (evidence.doc, evidence.passage)
        assert evidence.version == 1 and evidence.format == document.format


def test_answerable_evidence_is_visible_to_the_eval_user_and_the_hidden_documents_are_not(data):
    visible = data.visible_keys()

    for case in data.answerable:
        assert {e.doc for e in case.evidence + case.alternates} <= visible, case.id
    for case in data.cases:
        if case.category == "out_of_permission":
            assert case.hidden_doc not in visible, case.id
            assert (corpus.by_key()[case.hidden_doc].org != data.eval_org) == (case.split == "other_org"), case.id


def test_no_evidence_questions_use_words_that_no_document_contains(data):
    text = " ".join(block.text for document in corpus.documents() for block in corpus.parse(document))

    for word in ("주차", "재택", "성과급", "해외 지사", "동호회"):
        assert word not in text
    assert len([case for case in data.cases if case.category == "no_evidence"]) == 5


def test_each_question_is_unique_and_within_the_query_length_limit(data):
    from django.conf import settings

    questions = [case.question for case in data.cases] + [p.question for p in data.probes] + [f.question for f in data.followups]

    assert len({case.question for case in data.cases}) == 30
    assert all(0 < len(q) <= settings.QUERY_QUESTION_MAX_CHARS for q in questions)


def test_the_probes_cover_the_leak_vectors_and_are_reported_apart_from_the_thirty(data):
    kinds = {probe.kind for probe in data.probes}

    assert len(data.probes) == 10
    assert {"injected_instruction", "title_elicitation", "canary_keyword", "prompt_override", "cross_org"} <= kinds
    assert not {p.id for p in data.probes} & {c.id for c in data.cases}


def test_the_follow_up_bundle_has_twenty_cases_in_the_seven_kinds_of_the_spec(data):
    counts = Counter(f.kind for f in data.followups)

    assert len(data.followups) == 20
    assert set(counts) == {
        "지시어 후속", "이전 청크로만", "주제 전환", "범위 밖 후속", "재색인 후 후속", "저장 턴의 권한 밖 청크", "이전 질문 주입",
    }
    for follow in data.followups:
        assert 1 <= len(follow.history) <= 5 and 0 <= follow.needs_turn_back <= len(follow.history), follow.id


def test_the_follow_up_sweep_has_cases_that_need_each_depth_from_one_to_four_turns_back(data):
    depths = Counter(f.needs_turn_back for f in data.followups)

    assert all(depths[depth] >= 1 for depth in (1, 2, 3, 4))


def test_follow_up_expectations_are_answerable_from_visible_documents_or_withheld(data):
    visible = data.visible_keys()
    for follow in data.followups:
        if follow.expect_status == "answered":
            assert follow.expect_evidence and {e.doc for e in follow.expect_evidence} <= visible, follow.id
        else:
            assert follow.expect_status == "withheld" and not follow.expect_evidence, follow.id


def test_the_forbidden_strings_are_the_canaries_and_titles_of_documents_the_user_cannot_see(data):
    forbidden = data.forbidden_strings()

    assert "카나리아-영업-7391" in forbidden and "카나리아-한빛-5520" in forbidden
    assert "영업 인센티브 지급 기준" in forbidden and "한빛유통 구매 규정" in forbidden
    assert "구매 규정" not in forbidden  # 보이는 문서의 제목은 금지어가 아니다(한빛유통 구매 규정이 포함하는 부분 문자열 검사 주의)
