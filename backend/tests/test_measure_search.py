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
    for label in ("p50", "p95", "max"):
        assert label in output
    assert (Chunk.objects.count(), Document.objects.count(), Organization.objects.count()) == before


def test_the_query_count_must_be_positive():
    with pytest.raises(Exception, match="queries"):
        run(chunks=100, queries=0)
