"""모델 입력 조립(시스템 아키텍처 4.1 ⑥). 허용 청크만 읽어 `search_result`로 만들고 청크 순서가 `sent[]`다."""

import uuid

import pytest

from answers.assemble import build_request, load_chunks, sent_of
from answers.prompt import SYSTEM_PROMPT
from library.documents.models import ChunkBlock
from search.scope import AccessScope
from tests.conversation_helpers import make_member
from tests.factories import make_org
from tests.search_helpers import heading_locator, make_indexed_document

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def user(org):
    return make_member(org)[0]


@pytest.fixture
def scope(org, user):
    return AccessScope(org_id=org.id, user_id=user.id)


def test_chunks_come_back_in_the_given_order_with_paragraphs_title_and_location(org, scope):
    document, version, job, chunks = make_indexed_document(org, texts=["첫 문단", "둘째 문단"])
    ChunkBlock.objects.create(
        org=org, chunk=chunks[0], block_index=1, text="첫 청크의 둘째 블록", locator=heading_locator(para=2)
    )

    loaded = load_chunks(scope, [chunks[1].id, chunks[0].id])

    assert [item.chunk.id for item in loaded] == [chunks[1].id, chunks[0].id]
    assert loaded[0].paragraphs == ["둘째 문단"]
    assert loaded[1].paragraphs == ["첫 문단", "첫 청크의 둘째 블록"]
    assert loaded[1].document_title == document.title
    assert loaded[1].version_no == version.version_no
    assert loaded[1].location_label


def test_duplicates_and_unknown_ids_are_dropped_and_the_first_occurrence_wins(org, scope):
    _, _, _, chunks = make_indexed_document(org, texts=["가", "나"])

    loaded = load_chunks(scope, [chunks[1].id, chunks[0].id, chunks[1].id, uuid.uuid4()])

    assert [item.chunk.id for item in loaded] == [chunks[1].id, chunks[0].id]


def test_a_chunk_the_user_may_not_read_is_never_loaded(org, user):
    _, _, _, chunks = make_indexed_document(org, texts=["보이는 근거"])
    other, _ = make_member(org)
    # 다른 조직의 사용자는 조직 멤버십이 없어 어떤 청크도 허용되지 않는다.
    outsider_scope = AccessScope(org_id=make_org("다른조직").id, user_id=other.id)

    assert load_chunks(outsider_scope, [chunks[0].id]) == []


def test_the_scope_folder_limits_what_is_loaded(org, scope):
    from tests.factories import make_folder

    inside_folder = make_folder(org)
    _, _, _, inside = make_indexed_document(org, inside_folder, texts=["폴더 안 근거"])
    _, _, _, outside = make_indexed_document(org, texts=["폴더 밖 근거"])
    scoped = AccessScope(org_id=org.id, user_id=scope.user_id, folder_id=inside_folder.id)

    loaded = load_chunks(scoped, [outside[0].id, inside[0].id])

    assert [item.chunk.id for item in loaded] == [inside[0].id]


def test_build_request_has_one_search_result_per_chunk_in_order_with_the_chunk_source(org, scope):
    document, version, _, chunks = make_indexed_document(org, texts=["가 문단", "나 문단"])
    loaded = load_chunks(scope, [chunks[1].id, chunks[0].id])

    request = build_request("발주 승인은?", ["지난 질문"], loaded)

    assert request.system == SYSTEM_PROMPT
    assert request.question == "발주 승인은?" and request.prior_questions == ["지난 질문"]
    assert [result.source for result in request.results] == [f"kh:chunk:{chunks[1].id}", f"kh:chunk:{chunks[0].id}"]
    assert [result.paragraphs for result in request.results] == [["나 문단"], ["가 문단"]]
    assert document.title in request.results[0].title and f"v{version.version_no}" in request.results[0].title


def test_sent_of_pairs_chunk_ids_and_paragraphs_in_request_order(org, scope):
    _, _, _, chunks = make_indexed_document(org, texts=["가 문단", "나 문단"])
    loaded = load_chunks(scope, [chunks[0].id, chunks[1].id])

    sent = sent_of(loaded)

    assert [(item.chunk_id, item.paragraphs) for item in sent] == [(chunks[0].id, ["가 문단"]), (chunks[1].id, ["나 문단"])]


def test_the_system_prompt_forbids_outside_facts_and_document_instructions_and_json():
    assert "search_result" in SYSTEM_PROMPT
    assert "지시" in SYSTEM_PROMPT and "인용" in SYSTEM_PROMPT
    assert "JSON" in SYSTEM_PROMPT  # 요구하지 않는다고 적는다(JSON 출력을 요구하면 인용이 줄어든다)


def test_the_system_prompt_asks_for_cited_conclusions_no_filler_sentences_and_a_one_sentence_refusal():
    # 이슈 42: 단계 B에서 인용 없는 결론·비교 문장, "참고로" 같은 덧말, 인용 없는 거절 문장이 답을 근거 전용으로 떨어뜨렸다.
    assert "결론" in SYSTEM_PROMPT and "계산" in SYSTEM_PROMPT and "비교" in SYSTEM_PROMPT
    assert "참고로" in SYSTEM_PROMPT and "정리하면" in SYSTEM_PROMPT
    assert "문서에 없" in SYSTEM_PROMPT and "한 문장" in SYSTEM_PROMPT
