"""작업 조회와 재시도(API 명세서 3절 jobs 행, 8절 5항, 시스템 아키텍처 5.4). 작업은 문서의 관리 범위를 따른다."""

import uuid
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from library.documents.models import Document, IndexJob
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.document_helpers import make_document, make_job, make_member_user, make_ready_document, make_version
from tests.factories import make_department, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def boss(org):
    client, membership = admin_client(org, "boss")
    return client, membership.user


def failed_target(org, user, code="PARSE_TIMEOUT", **extra):
    """첫 색인이 실패한 문서(활성 버전 없음). 실패한 작업이 현재 목표다."""
    document = make_document(org, user=user, title="가상.md", format="md", **extra)
    version = make_version(document, status="FAILED", failure_code=code)
    job = make_job(version, status="FAILED", failure_code=code)
    Document.objects.filter(pk=document.pk).update(target_index_job_id=job.id)
    return document, version, job


def retry(client, org, job, **kwargs):
    return send(client, "post", api_url(org, f"jobs/{job.id}/retry/"), None, **kwargs)


# --- 조회 ---


def test_the_jobs_of_a_document_are_listed_newest_first(org, boss):
    client, user = boss
    document, v1, job1 = make_ready_document(org, user=user, title="가상.md", format="md")
    now = timezone.now()
    IndexJob.objects.filter(pk=job1.pk).update(queued_at=now - timedelta(minutes=10))
    v2 = make_version(document, version_no=2)
    newer = make_job(v2, kind="REPLACE")
    same_a, same_b = make_job(v2, kind="REINDEX"), make_job(v2, kind="REINDEX")
    IndexJob.objects.filter(pk__in=[newer.pk, same_a.pk, same_b.pk]).update(queued_at=now)

    response = client.get(api_url(org, f"documents/{document.id}/jobs/"))

    assert response.status_code == 200
    data = body(response)
    assert data["count"] == 4 and data["next"] is None
    tied = sorted([newer.id, same_a.id, same_b.id], key=str, reverse=True)
    assert [item["id"] for item in data["results"]] == [*map(str, tied), str(job1.id)]
    first = data["results"][-1]
    assert set(first) == {"id", "kind", "status", "version_no", "queued_at", "finished_at", "failure", "document_id", "retry_of", "started_at"}
    assert (first["kind"], first["status"], first["version_no"], first["document_id"]) == ("INITIAL", "READY", 1, str(document.id))
    paged = body(client.get(api_url(org, f"documents/{document.id}/jobs/?page_size=2&page=2")))
    assert (paged["count"], paged["previous"], len(paged["results"])) == (4, 1, 2)


def test_a_job_detail_shows_the_failure_and_the_retry_origin(org, boss):
    client, user = boss
    document, version, failed = failed_target(org, user, "PDF_NO_TEXT")
    again = make_job(version, kind="RETRY", retry_of_job=failed)

    data = body(client.get(api_url(org, f"jobs/{failed.id}/")))
    retried = body(client.get(api_url(org, f"jobs/{again.id}/")))

    assert data["failure"] == {"code": "PDF_NO_TEXT", "message": "텍스트가 없는 PDF(스캔본)입니다.", "next_action": "REPLACE_FILE"}
    assert data["retry_of"] is None and data["document_id"] == str(document.id)
    assert retried["retry_of"] == str(failed.id) and retried["failure"] is None


def test_job_reads_follow_the_documents_management_scope_and_hide_everything_else(org, boss):
    client, user = boss
    purchasing, sales = make_department(org, "구매팀"), make_department(org, "영업팀")
    sales_client, _ = admin_client(org, "sales", sales)
    document, _, job = make_ready_document(org, user=user, visibility="DEPARTMENTS", departments=[purchasing])
    foreign_org = make_org("남의 조직")
    _, _, foreign_job = make_ready_document(foreign_org, user=make_member_user(foreign_org))
    member = make_user("member")
    make_membership(org, member, "MEMBER")

    assert client.get(api_url(org, f"jobs/{job.id}/")).status_code == 200
    for url in (f"jobs/{job.id}/", f"documents/{document.id}/jobs/"):
        assert sales_client.get(api_url(org, url)).status_code == 404
    assert client.get(api_url(org, f"jobs/{foreign_job.id}/")).status_code == 404
    assert client.get(api_url(org, f"jobs/{uuid.uuid4()}/")).status_code == 404
    assert client.get(api_url(org, "jobs/not-a-uuid/")).status_code == 404
    assert logged_in_client("member").get(api_url(org, f"jobs/{job.id}/")).status_code == 403
    Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())
    assert client.get(api_url(org, f"jobs/{job.id}/")).status_code == 404


def test_jobs_of_a_hidden_pending_documents_owner_only(org):
    purchasing = make_department(org, "구매팀")
    owner_client, owner = admin_client(org, "owner", purchasing)
    colleague_client, _ = admin_client(org, "colleague", purchasing)
    document, _, job = failed_target(org, owner.user, visibility="DEPARTMENTS", departments=[purchasing])
    Document.objects.filter(pk=document.pk).update(lifecycle="DRAFT", target_index_job_id=None)  # 저장 전 문서의 이름은 만든 사람만

    assert owner_client.get(api_url(org, f"jobs/{job.id}/")).status_code == 200
    assert colleague_client.get(api_url(org, f"jobs/{job.id}/")).status_code == 404


# --- idempotency_key로 찾기 ---


def test_a_job_can_be_found_by_the_idempotency_key_of_the_request_that_made_it(org, boss):
    client, user = boss
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle="UPLOAD_PENDING")
    key = uuid.uuid4()
    send(client, "post", api_url(org, f"documents/{document.id}/file/"), {"file": SimpleUploadedFile("가상.md", "# 가상".encode())}, key=key, multipart=True)

    response = client.get(api_url(org, f"jobs/?idempotency_key={key}"))

    assert response.status_code == 200
    data = body(response)
    job = IndexJob.objects.get(document=document)
    assert (data["count"], [item["id"] for item in data["results"]]) == (1, [str(job.id)])
    assert data["results"][0]["status"] == "QUEUED"


def test_an_unknown_other_users_or_non_job_key_is_an_empty_list(org, boss):
    client, user = boss
    other_client, _ = admin_client(org, "other")
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle="UPLOAD_PENDING")
    key = uuid.uuid4()
    send(client, "post", api_url(org, f"documents/{document.id}/file/"), {"file": SimpleUploadedFile("가상.md", "# 가상".encode())}, key=key, multipart=True)
    rename_key = uuid.uuid4()
    send(client, "patch", api_url(org, f"documents/{document.id}/"), {"title": "새 이름.md"}, key=rename_key)

    for query in (uuid.uuid4(), rename_key):
        response = client.get(api_url(org, f"jobs/?idempotency_key={query}"))
        assert (response.status_code, body(response)["count"], body(response)["results"]) == (200, 0, [])
    assert body(other_client.get(api_url(org, f"jobs/?idempotency_key={key}")))["count"] == 0  # 본인이 보낸 키만


def test_a_found_job_of_a_document_that_left_the_scope_is_hidden(org, boss):
    client, user = boss
    document = make_document(org, user=user, title="가상.md", format="md", lifecycle="UPLOAD_PENDING")
    key = uuid.uuid4()
    send(client, "post", api_url(org, f"documents/{document.id}/file/"), {"file": SimpleUploadedFile("가상.md", "# 가상".encode())}, key=key, multipart=True)
    Document.objects.filter(pk=document.pk).update(deleted_at=timezone.now())

    assert body(client.get(api_url(org, f"jobs/?idempotency_key={key}")))["count"] == 0


@pytest.mark.parametrize("query", ["", "?idempotency_key=nope", "?idempotency_key="])
def test_the_idempotency_key_parameter_is_required_and_must_be_a_uuid(org, boss, query):
    client, _ = boss

    response = client.get(api_url(org, f"jobs/{query}"))

    assert (response.status_code, body(response)["code"]) == (400, "INVALID_INPUT")
    assert body(response)["errors"][0]["field"] == "/idempotency_key"


# --- 재시도 ---


def test_retrying_a_failed_target_creates_a_retry_job_on_the_same_version(org, boss):
    client, user = boss
    document, version, failed = failed_target(org, user, "PARSE_TIMEOUT")

    response = retry(client, org, failed)

    assert response.status_code == 202
    data = body(response)
    assert (data["job"]["kind"], data["job"]["status"], data["job"]["retry_of"]) == ("RETRY", "QUEUED", str(failed.id))
    assert data["target_job"]["id"] == data["job"]["id"]
    new_job = IndexJob.objects.get(id=data["job"]["id"])
    assert (new_job.version_id, new_job.retry_of_job_id, new_job.requested_by_user_id) == (version.id, failed.id, user.id)
    document.refresh_from_db()
    assert document.target_index_job_id == new_job.id
    version.refresh_from_db()
    assert (version.status, version.failure_code) == ("VALIDATED", None)  # 실패 표시를 걷어 다시 색인할 수 있다
    assert IndexJob.objects.get(pk=failed.pk).status == "FAILED"  # 옛 작업 기록은 그대로


def test_retrying_a_failed_replacement_keeps_the_active_version_active(org, boss):
    client, user = boss
    document, v1, job1 = make_ready_document(org, user=user, title="가상.md", format="md")
    v2 = make_version(document, version_no=2, status="FAILED", failure_code="EMBEDDING_FAILED")
    failed = make_job(v2, kind="REPLACE", status="FAILED", failure_code="EMBEDDING_FAILED")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=failed.id)

    response = retry(client, org, failed)

    assert response.status_code == 202
    v1.refresh_from_db()
    document.refresh_from_db()
    assert v1.status == "ACTIVE" and document.active_version_id == v1.id


def test_the_same_retry_key_replays_and_a_second_key_on_the_same_job_is_not_retryable(org, boss):
    client, user = boss
    _, _, failed = failed_target(org, user, "PARSE_TIMEOUT")
    key = uuid.uuid4()

    first, replay = retry(client, org, failed, key=key), retry(client, org, failed, key=key)
    second = retry(client, org, failed)

    assert (first.status_code, replay.status_code, second.status_code) == (202, 202, 409)
    assert body(first) == body(replay)
    assert body(second)["code"] == "JOB_NOT_RETRYABLE"
    assert IndexJob.objects.filter(document=failed.document).count() == 2


def test_a_job_that_is_not_the_current_target_is_not_retryable(org, boss):
    client, user = boss
    document, version, old_failed = failed_target(org, user, "PARSE_TIMEOUT")
    newer = make_job(make_version(document, version_no=2), kind="REPLACE")
    Document.objects.filter(pk=document.pk).update(target_index_job_id=newer.id)

    response = retry(client, org, old_failed)

    assert (response.status_code, body(response)["code"]) == (409, "JOB_NOT_RETRYABLE")
    assert IndexJob.objects.filter(document=document).count() == 2


@pytest.mark.parametrize("status", ["QUEUED", "READY"])
def test_a_job_that_did_not_fail_is_not_retryable(org, boss, status):
    client, user = boss
    document, _, job = make_ready_document(org, user=user)
    IndexJob.objects.filter(pk=job.pk).update(status=status, finished_at=timezone.now() if status == "READY" else None)

    response = retry(client, org, job)

    assert (response.status_code, body(response)["code"]) == (409, "JOB_NOT_RETRYABLE")


@pytest.mark.parametrize("code", ["PDF_NO_TEXT", "PDF_ENCRYPTED", "PDF_CORRUPTED", "PDF_PAGE_LIMIT", "LIMIT_EXCEEDED", "ARCHIVE_TOO_LARGE", "PARSE_RESOURCE_LIMIT"])
def test_an_input_failure_is_not_retryable_and_points_at_replacing_the_file(org, boss, code):
    client, user = boss
    _, _, failed = failed_target(org, user, code)

    response = retry(client, org, failed)

    assert response.status_code == 409
    data = body(response)
    assert (data["code"], data["next_action"]) == ("JOB_NOT_RETRYABLE", "REPLACE_FILE")
    assert IndexJob.objects.filter(document=failed.document).count() == 1


@pytest.mark.parametrize("code", ["PARSE_TIMEOUT", "EMBEDDING_FAILED", "INTERNAL_ERROR", "WORKER_LOST", "LOCATOR_MISMATCH"])
def test_other_failures_can_be_retried(org, boss, code):
    client, user = boss
    _, _, failed = failed_target(org, user, code)

    assert retry(client, org, failed).status_code == 202


def test_the_failure_text_the_worker_recorded_wins_over_the_table(org, boss):
    client, user = boss
    document, _, failed = failed_target(org, user, "PARSE_TIMEOUT")
    IndexJob.objects.filter(pk=failed.pk).update(failure_message="시간이 오래 걸렸습니다.", next_action="CONTACT_OPERATOR")

    data = body(client.get(api_url(org, f"jobs/{failed.id}/")))

    assert data["failure"] == {"code": "PARSE_TIMEOUT", "message": "시간이 오래 걸렸습니다.", "next_action": "CONTACT_OPERATOR"}


def test_retry_needs_a_key_and_respects_scope_and_roles(org, boss):
    client, user = boss
    sales = make_department(org, "영업팀")
    sales_client, _ = admin_client(org, "sales", sales)
    _, _, failed = failed_target(org, user, "PARSE_TIMEOUT")
    member = make_user("member")
    make_membership(org, member, "MEMBER")

    assert retry(client, org, failed, key=None).status_code == 400
    assert retry(sales_client, org, failed).status_code == 404
    assert retry(logged_in_client("member"), org, failed).status_code == 403
    assert send(client, "post", api_url(org, f"jobs/{uuid.uuid4()}/retry/"), None).status_code == 404
    assert send(client, "post", api_url(org, "jobs/not-a-uuid/retry/"), None).status_code == 404
    assert IndexJob.objects.filter(document=failed.document).count() == 1


def test_one_key_that_produced_several_jobs_returns_all_of_them_newest_first(org, boss):
    # 같은 키가 다른 작업·대상에 쓰이면 202 기록이 여럿일 수 있다(멱등 범위는 작업+대상+키). 모두 돌려주고 queued_at DESC, id DESC로 정렬한다.
    from idempotency.models import IdempotencyRecord

    client, user = boss
    key = uuid.uuid4()
    jobs = []
    for number in range(3):
        document, _, job = make_ready_document(org, user=user, title=f"가상{number}.md", format="md")
        IndexJob.objects.filter(pk=job.pk).update(queued_at=timezone.now() - timedelta(minutes=10 - number))
        IdempotencyRecord.objects.create(
            org=org, user=user, operation=f"documents.op{number}", target_key=str(document.id), key=key,
            request_hash=f"{number}" * 64, response_status=202, response_body={"job": {"id": str(job.id)}},
        )
        jobs.append(job)
    other_user_record_doc, _, other_job = make_ready_document(org, user=user, title="다른 사람.md", format="md")
    stranger_client, stranger = admin_client(org, "stranger")
    IdempotencyRecord.objects.create(
        org=org, user=stranger.user, operation="documents.file", target_key=str(other_job.document_id), key=key,
        request_hash="9" * 64, response_status=202, response_body={"job": {"id": str(other_job.id)}},
    )

    data = body(client.get(api_url(org, f"jobs/?idempotency_key={key}")))

    assert data["count"] == 3
    assert [item["id"] for item in data["results"]] == [str(job.id) for job in reversed(jobs)]  # 가장 최근이 먼저
    assert [item["id"] for item in body(stranger_client.get(api_url(org, f"jobs/?idempotency_key={key}")))["results"]] == [str(other_job.id)]
