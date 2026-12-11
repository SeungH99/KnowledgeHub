"""질의·지출 시험 도우미. 서비스를 거치지 않고 질의 기록과 호출 기록 행을 직접 만든다. 이름은 모두 가상이다."""

from datetime import timedelta
from uuid import uuid4

from django.utils import timezone

from answers.models import GenerationCall, InProgressQuery, QueryRecord


def make_query_record(org, user, *, status="WITHHELD", used_chunk_ids=(), **extra):
    return QueryRecord.objects.create(
        org=org,
        user=user,
        request_id=extra.pop("request_id", f"req-{uuid4().hex[:8]}"),
        status=status,
        used_chunk_ids=list(used_chunk_ids),
        decided_at=extra.pop("decided_at", timezone.now()),
        retrieval_path=extra.pop("retrieval_path", "HYBRID"),
        **extra,
    )


def make_generation_call(record, *, outcome="OK", session_ref=None, **extra):
    return GenerationCall.objects.create(
        org_id=record.org_id,
        query_record=record,
        requested_model="claude-sonnet-5-5",
        outcome=outcome,
        cost_reserved=extra.pop("cost_reserved", 1000),
        session_ref=session_ref,
        **extra,
    )


def make_in_progress(org, user, visit=None, *, client_ip=None, expired=False):
    now = timezone.now()
    return InProgressQuery.objects.create(
        org=org,
        user=user,
        demo_visit=visit,
        client_ip=client_ip,
        started_at=now - timedelta(hours=2) if expired else now,
        expires_at=now - timedelta(hours=1) if expired else now + timedelta(hours=1),
    )
