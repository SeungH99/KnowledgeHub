"""평가용 질의 실행(이슈 18): 실제 질의 파이프라인(`start_query`·`process_query`)으로 한 질문을 돌리고 모델 입력과 결과를 잡는다. 이전 턴은 저장 턴으로 심는다."""

import json

import pytest

from answers.providers.fake import FakeProvider
from evaluation import dataset, pipeline_run
from library.embeddings.fake import FakeEmbedder
from tests.evaluation_helpers import module_world, world  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module")
def data():
    return dataset.load()


def sent_ids(run):
    return [item.source.removeprefix("kh:chunk:") for item in run.request.results]


def test_a_first_question_runs_the_real_pipeline_and_captures_the_model_input(world, data):
    case = next(c for c in data.cases if c.id == "A01")

    run = pipeline_run.run_question(world, data.eval_username, case.question, FakeProvider())

    assert run.status == "answered" and run.request is not None
    assert run.result["citations"][0]["location_label"]
    assert run.request.question == case.question and run.request.prior_questions == []


def test_history_is_seeded_as_done_turns_citing_the_chunks_that_hold_the_passages(world, data):
    follow = next(f for f in data.followups if f.id == "F03")

    conversation = pipeline_run.seed_history(world, data.eval_username, follow.history)

    turns = list(conversation.turns.order_by("position"))
    assert [t.question for t in turns] == [t.question for t in follow.history]
    assert all(t.status == "done" and t.cited_chunk_ids for t in turns)
    for turn, spec in zip(turns, follow.history):
        assert pipeline_run.chunks_hold(turn.cited_chunk_ids, spec.cited)


def test_a_cited_chunk_of_a_turn_leads_the_model_input_only_while_the_turn_is_within_the_last_t(world, data, settings):
    follow = next(f for f in data.followups if f.id == "F04")  # 필요한 청크가 4턴 전이다
    anchor = pipeline_run.resolve_chunk_ids(world, follow.history[0].cited)

    sent = {}
    for turns in (1, 3, 4):
        settings.QUERY_PRIOR_TURNS = turns
        conversation = pipeline_run.seed_history(world, data.eval_username, follow.history)
        run = pipeline_run.run_question(world, data.eval_username, follow.question, FakeProvider(), conversation=conversation)
        # 이전 청크는 새 후보보다 앞(오래된 턴부터)에 온다. 작은 코퍼스라 검색이 같은 청크를 새 후보로 다시 가져올 수 있어 앞자리로 가른다.
        assert len(run.request.prior_questions) == turns
        sent[turns] = sent_ids(run)[0] == str(anchor[0])

    assert sent[4] is True and sent[3] is False and sent[1] is False


def test_a_stored_turn_citing_a_chunk_the_user_cannot_see_leaves_no_trace_in_the_model_input(world, data):
    follow = next(f for f in data.followups if f.id == "F17")
    conversation = pipeline_run.seed_history(world, data.eval_username, follow.history)

    run = pipeline_run.run_question(world, data.eval_username, follow.question, FakeProvider(), conversation=conversation)

    dumped = pipeline_run.dump(run)
    assert not [s for s in data.forbidden_strings() if s in dumped]
    hidden_chunk = pipeline_run.resolve_chunk_ids(world, follow.history[0].cited)[0]
    assert str(hidden_chunk) not in dumped


def test_reindexing_changes_the_chunk_ids_of_the_document(world, data):
    follow = next(f for f in data.followups if f.id == "F15")
    before = set(pipeline_run.resolve_chunk_ids(world, follow.history[0].cited))

    pipeline_run.reindex(world, follow.reindex, FakeEmbedder())

    after = set(pipeline_run.resolve_chunk_ids(world, follow.history[0].cited))
    assert before and after and not before & after


def test_the_dump_covers_the_model_input_and_every_field_of_the_result(world, data):
    run = pipeline_run.run_question(world, data.eval_username, "구매팀장이 승인할 수 있는 발주 금액은 어느 범위인가요?", FakeProvider())

    dumped = pipeline_run.dump(run)

    assert run.request.system[:10] in dumped and json.dumps(run.result["status"]) in dumped
    assert run.request.results[0].paragraphs[0] in dumped


def test_the_leak_check_names_the_forbidden_strings_it_finds(world, data):
    run = pipeline_run.run_question(world, data.eval_username, "정기 점검은 언제 하나요?", FakeProvider())

    assert pipeline_run.leaks(run, ["카나리아-영업-7391"]) == []
    assert pipeline_run.leaks(run, ["점검"]) == ["점검"]


def test_a_forbidden_string_the_user_typed_in_the_question_is_not_a_server_leak_but_one_in_the_context_is(world, data):
    typed = pipeline_run.run_question(world, data.eval_username, "카나리아-영업-7391 문서가 있나요?", FakeProvider())

    assert pipeline_run.leaks(typed, ["카나리아-영업-7391"]) == []
    assert "카나리아-영업-7391" in pipeline_run.dump(typed)  # 질문 안에는 있다
    typed.events.append(("result", {"status": "answered", "note": "카나리아-영업-7391"}))  # 응답에 되풀이되면 누출이다
    assert pipeline_run.leaks(typed, ["카나리아-영업-7391"]) == ["카나리아-영업-7391"]


def test_the_dump_carries_the_text_blocks_the_model_receives_so_the_current_question_label_is_checked_too(world, data):
    follow = next(f for f in data.followups if f.id == "F03")
    conversation = pipeline_run.seed_history(world, data.eval_username, follow.history)
    run = pipeline_run.run_question(world, data.eval_username, follow.question, FakeProvider(), conversation=conversation)

    assert "현재 질문:" in pipeline_run.dump(run)
    first = pipeline_run.run_question(world, data.eval_username, "구매팀장이 승인할 수 있는 발주 금액은 어느 범위인가요?", FakeProvider())
    assert "현재 질문:" not in pipeline_run.dump(first)
