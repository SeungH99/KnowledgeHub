"""하이브리드 후보(시스템 아키텍처 3.3, ERD 5절): pg_bigm 키워드 + pgvector 정확 검색 + RRF. 두 갈래 모두 ACL을 순위 계산 전에 적용한다."""

import uuid

import pytest
from django.db import OperationalError, connection
from django.utils import timezone

from config.api_exceptions import ProblemError
from library.documents.models import ChunkEmbedding, Document
from library.embeddings.errors import EmbeddingFailed
from library.embeddings.fake import FakeEmbedder
from organizations.models import DepartmentMembership, Membership, Role
from search import hybrid
from search.api import candidates
from search.scope import AccessScope
from tests.factories import make_department, make_folder, make_membership, make_org, make_user
from tests.search_helpers import make_indexed_document

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def reader(org):
    user = make_user("reader")
    make_membership(org, user, Role.MEMBER)
    return user


def scope_of(org, user, folder=None):
    return AccessScope(org_id=org.id, user_id=user.id, folder_id=folder.id if folder else None)


def found(org, user, query, folder=None, **kwargs):
    return candidates(scope_of(org, user, folder), query, **kwargs)


def chunk_ids(result):
    return [candidate.chunk_id for candidate in result.candidates]


# --- RRF ---


def test_rrf_scores_a_chunk_found_by_both_lists_above_chunks_found_by_one():
    both, only_keyword, only_vector = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    merged = hybrid.rrf_merge([only_keyword, both], [both, only_vector], k=60)

    assert [item.chunk_id for item in merged] == [both, only_keyword, only_vector]
    assert merged[0].score == pytest.approx(1 / 62 + 1 / 61)
    assert (merged[0].keyword_rank, merged[0].vector_rank) == (2, 1)
    assert (merged[1].keyword_rank, merged[1].vector_rank) == (1, None)


def test_rrf_breaks_score_ties_by_chunk_id_for_a_stable_order():
    first, second = sorted([uuid.uuid4(), uuid.uuid4()], key=str)

    assert [item.chunk_id for item in hybrid.rrf_merge([second], [first], k=60)] == [first, second]


# --- 키워드 갈래 ---


def test_a_two_syllable_keyword_finds_the_chunk(org, reader):
    _, _, _, chunks = make_indexed_document(org, text="구매 승인 절차는 팀장이 확인한다.")
    make_indexed_document(org, text="출장비 정산 방법")

    result = found(org, reader, "구매")

    assert chunk_ids(result)[0] == chunks[0].id
    assert result.keyword_hits == 1


def test_keyword_ranking_prefers_the_chunk_that_shares_more_of_the_query(org, reader):
    _, _, _, best = make_indexed_document(org, text="출장비 정산은 매월 말일까지 한다")
    _, _, _, partial = make_indexed_document(org, text="출장비 지급 안내")

    result = found(org, reader, "출장비 정산")

    keyword_order = [c.chunk_id for c in sorted((c for c in result.candidates if c.keyword_rank), key=lambda c: c.keyword_rank)]
    assert keyword_order == [best[0].id, partial[0].id]


def test_query_punctuation_and_like_wildcards_are_not_patterns(org, reader):
    _, _, _, exact = make_indexed_document(org, text="환급률 100 퍼센트")
    make_indexed_document(org, text="전혀 다른 내용")

    result = found(org, reader, '"100%"?! _ %', embedder=NoVectors())

    assert chunk_ids(result) == [exact[0].id]


def test_per_word_chunk_counts_come_from_the_acl_source_and_never_reveal_hidden_chunks(org, reader):
    purchasing = make_department(org, "구매팀")
    make_indexed_document(org, text="비밀 구매 절차 비밀 구매", visibility="DEPARTMENTS", departments=[purchasing])
    make_indexed_document(org, text="공개 구매 안내")
    make_indexed_document(org, text="출장 정산 안내")

    counts = hybrid.word_chunk_counts(scope_of(org, reader), ["구매", "비밀", "안내", "없는낱말"])

    assert counts == {"구매": 1, "비밀": 0, "안내": 2, "없는낱말": 0}


def test_a_keyword_query_without_words_is_a_programming_error_not_broken_sql(org, reader):
    with pytest.raises(ValueError):
        hybrid.keyword_query(scope_of(org, reader), "어떻게 되나요?", [])


# --- 벡터 갈래 ---


def test_the_vector_leg_finds_a_chunk_without_any_keyword_hit(org, reader):
    # 본문과 질의가 글자로 겹치지 않아도, 임베딩이 질의와 같으면 벡터 갈래가 찾는다.
    _, _, _, chunks = make_indexed_document(org, text="전혀 다른 본문")
    ChunkEmbedding.objects.filter(chunk=chunks[0]).update(embedding=FakeEmbedder().embed_query("질의 문장"))

    result = found(org, reader, "질의 문장")

    assert chunk_ids(result) == [chunks[0].id]
    assert (result.candidates[0].keyword_rank, result.candidates[0].vector_rank) == (None, 1)
    assert result.keyword_hits == 0
    assert result.top_similarity == pytest.approx(1.0)


def test_only_vectors_of_the_current_embedding_model_are_compared(org, reader):
    _, _, _, chunks = make_indexed_document(org, text="모델 키 확인 본문")
    ChunkEmbedding.objects.filter(chunk=chunks[0]).update(model_key="옛-모델")

    result = found(org, reader, "xyz")

    assert chunk_ids(result) == []


# --- ACL을 순위 전에 ---


def test_both_legs_apply_the_acl_before_ranking(org, reader):
    purchasing = make_department(org, "구매팀")
    secret, _, _, secret_chunks = make_indexed_document(org, text="비밀 구매 절차 비밀 구매", visibility="DEPARTMENTS", departments=[purchasing])
    _, _, _, open_chunks = make_indexed_document(org, text="공개 구매 안내")

    result = found(org, reader, "비밀 구매 절차 비밀 구매")

    assert chunk_ids(result) == [open_chunks[0].id]
    assert secret_chunks[0].id not in chunk_ids(result)
    DepartmentMembership.objects.create(org=org, department=purchasing, user=reader)
    assert chunk_ids(found(org, reader, "비밀 구매 절차 비밀 구매"))[0] == secret_chunks[0].id


def test_a_revoked_membership_sees_no_candidates_on_the_next_query(org, reader):
    make_indexed_document(org, text="구매 규정")
    assert chunk_ids(found(org, reader, "구매 규정"))

    Membership.objects.filter(org=org, user=reader).update(revoked_at=timezone.now())

    result = found(org, reader, "구매 규정")
    assert (chunk_ids(result), result.keyword_hits, result.top_similarity) == ([], 0, None)


def test_stale_and_deleted_documents_never_become_candidates(org, reader):
    deleted, _, _, deleted_chunks = make_indexed_document(org, text="지워진 구매 문서")
    Document.objects.filter(pk=deleted.pk).update(deleted_at=timezone.now())

    assert chunk_ids(found(org, reader, "지워진 구매 문서")) == []


def test_a_folder_scope_limits_candidates_but_never_widens_them(org, reader):
    inside, outside = make_folder(org, name="구매"), make_folder(org, name="영업")
    _, _, _, in_chunks = make_indexed_document(org, inside, text="출장 규정 안내")
    _, _, _, out_chunks = make_indexed_document(org, outside, text="출장 규정 안내")

    assert chunk_ids(found(org, reader, "출장 규정", folder=inside)) == [in_chunks[0].id]
    assert chunk_ids(found(org, reader, "출장 규정", folder=make_folder(make_org("다른 조직")))) == []


# --- 입력과 실패 ---


class NoVectors:
    """벡터 갈래를 건너뛰어 키워드만 보려는 시험용 임베더(0벡터는 낱말이 없는 글이라 아무것도 가깝지 않다)."""

    model_key = "none"

    def embed_query(self, text):
        return [1.0] + [0.0] * 1023


def test_a_blank_query_returns_nothing_and_never_calls_the_embedder(org, reader):
    make_indexed_document(org)

    class Boom:
        model_key = "boom"

        def embed_query(self, text):
            raise AssertionError("빈 질의는 임베딩하지 않는다")

    for blank in ("", "   ", "?!"):
        assert chunk_ids(found(org, reader, blank, embedder=Boom())) == []


def test_a_query_of_only_stop_words_still_runs_the_vector_leg_and_skips_the_keyword_leg(org, reader):
    _, _, _, chunks = make_indexed_document(org, text="전혀 다른 본문")
    ChunkEmbedding.objects.filter(chunk=chunks[0]).update(embedding=FakeEmbedder().embed_query("어떻게 되나요?"))

    result = found(org, reader, "어떻게 되나요?")

    assert hybrid.keywords("어떻게 되나요?") == []
    assert chunk_ids(result) == [chunks[0].id]
    assert (result.candidates[0].keyword_rank, result.candidates[0].vector_rank) == (None, 1)
    assert result.keyword_hits == 0 and result.top_similarity == pytest.approx(1.0)


def test_particle_stripped_keywords_find_chunks_that_carry_another_particle(org, reader):
    _, _, _, chunks = make_indexed_document(org, text="회의실은 그룹웨어에서 예약한다.")
    make_indexed_document(org, text="출장비 정산 안내")

    result = found(org, reader, "회의실을 예약해 놓으면?", embedder=NoVectors())

    assert chunk_ids(result) == [chunks[0].id]


def test_an_embedding_failure_is_a_503_search_unavailable(org, reader):
    make_indexed_document(org)

    class Down:
        model_key = "down"

        def embed_query(self, text):
            raise EmbeddingFailed("공급자 오류")

    with pytest.raises(ProblemError) as raised:
        found(org, reader, "구매", embedder=Down())

    assert raised.value.problem_code == "SEARCH_UNAVAILABLE"


def test_a_database_timeout_is_a_503_search_unavailable(org, reader, monkeypatch):
    make_indexed_document(org)

    def cancelled(*args, **kwargs):
        raise OperationalError("canceling statement due to statement timeout")

    monkeypatch.setattr(hybrid, "_keyword_rows", cancelled)

    with pytest.raises(ProblemError) as raised:
        found(org, reader, "구매")

    assert raised.value.problem_code == "SEARCH_UNAVAILABLE"


def test_the_query_embedding_uses_the_fake_backend_by_default(org, reader):
    _, _, _, chunks = make_indexed_document(org, text="기본 임베더 확인")

    assert chunk_ids(found(org, reader, "확인 임베더 기본")) == [chunks[0].id]
    assert FakeEmbedder.model_key == "fake-hash-1024"


def test_the_result_limit_caps_the_merged_candidates(org, reader):
    for index in range(5):
        make_indexed_document(org, text=f"구매 규정 {index}")

    assert len(found(org, reader, "구매 규정", limit=3).candidates) == 3


# --- pg_bigm 인덱스(OPEN-03) ---


def test_the_chunk_text_has_a_gin_bigm_index_that_a_two_syllable_like_can_use(org):
    for index in range(30):
        make_indexed_document(org, text=f"구매 규정 {index}번째 안내문")
    with connection.cursor() as cursor:
        cursor.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'chunk_text_bigm_idx'")
        definition = cursor.fetchone()
        cursor.execute("SET LOCAL enable_seqscan = off")
        cursor.execute("EXPLAIN SELECT id FROM library_chunk WHERE lower(text) LIKE lower(%s)", ["%구매%"])
        plan = "\n".join(row[0] for row in cursor.fetchall())

    assert definition is not None and "gin_bigm_ops" in definition[0] and "lower(text)" in definition[0]
    assert "Bitmap Index Scan on chunk_text_bigm_idx" in plan


def test_the_statement_timeout_does_not_leak_out_of_candidates_inside_an_outer_transaction(org, reader):
    from django.db import transaction

    make_indexed_document(org, text="구매 규정")

    def current_timeout():
        with connection.cursor() as cursor:
            cursor.execute("SHOW statement_timeout")
            return cursor.fetchone()[0]

    with transaction.atomic():
        before = current_timeout()
        found(org, reader, "구매 규정")
        after = current_timeout()

    assert after == before
    assert before != "5s"


def test_a_failed_query_inside_an_outer_transaction_also_restores_the_timeout(org, reader, monkeypatch):
    from django.db import transaction

    make_indexed_document(org)

    def broken(*args, **kwargs):
        raise OperationalError("canceling statement due to statement timeout")

    monkeypatch.setattr(hybrid, "_keyword_rows", broken)

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SHOW statement_timeout")
            before = cursor.fetchone()[0]
        with pytest.raises(ProblemError):
            found(org, reader, "구매")
        with connection.cursor() as cursor:
            cursor.execute("SHOW statement_timeout")
            assert cursor.fetchone()[0] == before


def test_a_code_bug_in_the_query_is_not_hidden_as_a_503(org, reader, monkeypatch):
    from django.db import ProgrammingError

    make_indexed_document(org)

    def broken(*args, **kwargs):
        raise ProgrammingError("column does not exist")

    monkeypatch.setattr(hybrid, "_keyword_rows", broken)

    with pytest.raises(ProgrammingError):
        found(org, reader, "구매")


def test_a_timeout_is_logged_with_the_original_error_before_the_503(org, reader, monkeypatch, caplog):
    make_indexed_document(org)

    def cancelled(*args, **kwargs):
        raise OperationalError("canceling statement due to statement timeout")

    monkeypatch.setattr(hybrid, "_keyword_rows", cancelled)

    with caplog.at_level("ERROR", logger="knowledgehub.search"):
        with pytest.raises(ProblemError):
            found(org, reader, "구매")

    assert any("statement timeout" in (record.exc_text or record.getMessage()) for record in caplog.records)


def test_keyword_search_ignores_letter_case_in_both_directions(org, reader):
    _, _, _, upper = make_indexed_document(org, text="PDF 변환 안내문")
    _, _, _, lower = make_indexed_document(org, text="excel 서식 안내문")

    assert chunk_ids(found(org, reader, "pdf", embedder=NoVectors())) == [upper[0].id]
    assert chunk_ids(found(org, reader, "EXCEL", embedder=NoVectors())) == [lower[0].id]
