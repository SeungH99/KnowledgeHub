"""manage.py measure_search: 합성 가상 코퍼스로 pg_bigm 2음절 EXPLAIN과 검색 p95를 재는 도구(OPEN-03·04). 쓴 행은 남기지 않는다."""

from io import StringIO

import pytest
from django.core.management import call_command

from library.documents.models import Chunk, Document
from organizations.models import Organization

pytestmark = pytest.mark.django_db


def run(**options):
    out = StringIO()
    call_command("measure_search", stdout=out, **options)
    return out.getvalue()


def test_it_reports_the_bitmap_scan_plan_percentiles_and_leaves_no_rows_behind():
    before = (Chunk.objects.count(), Document.objects.count(), Organization.objects.count())

    output = run(chunks=400, queries=20)

    assert "Bitmap Index Scan on chunk_text_bigm_idx" in output
    assert "chunks: 400" in output
    # 키워드·벡터 계획은 운영 질의(search/hybrid.py)와 같은 SQL 조립기로 만든다.
    assert "bigm_similarity(lower(c.text)" in output
    assert "<=>" in output
    for label in ("p50", "p95", "max"):
        assert label in output
    assert (Chunk.objects.count(), Document.objects.count(), Organization.objects.count()) == before


def test_the_query_count_must_be_positive():
    with pytest.raises(Exception, match="queries"):
        run(chunks=100, queries=0)


def test_the_synthetic_data_hash_cannot_overflow_at_int_min():
    # abs(hashtext(...))는 INT_MIN에서 정수 넘침이다. bigint로 바꾼 뒤 abs를 쓴다.
    from pathlib import Path

    source = (Path(__file__).resolve().parent.parent / "search/management/commands/measure_search.py").read_text(encoding="utf-8")

    assert source.count("abs(hashtext(") == source.count("::bigint)") > 0
