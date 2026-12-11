"""새 문서 만들기 -> 편집 시작 -> 자동 저장 -> 첫 저장 -> 색인 워커 -> 다시 편집해 저장(KH-F13). HTTP와 진짜 색인 워커(가짜 임베딩)로 확인한다.

[저장]이 만든 새 버전은 업로드와 같은 큐 행(QUEUED 작업)이라 워커가 색인하고, 끝나면 검색 ACL을 지나 읽을 수 있다.
"""

import pytest

from library.documents.models import Chunk, Document, DocumentVersion, IndexJob
from library.embeddings.fake import FakeEmbedder
from library.folders.models import Folder
from library.indexing.worker import Worker
from organizations.models import Role
from search.api import allowed_documents
from search.scope import AccessScope
from tests.api_client import body, logged_in_client
from tests.document_api import admin_client, api_url, send
from tests.editing_helpers import doc_path, put_draft, save, start_editing
from tests.factories import make_membership, make_org, make_user

pytestmark = pytest.mark.django_db(transaction=True)

CONTENT = "# 가상 출장비 규정\n\n출장비는 사전에 승인받아야 합니다.\n\n정산은 다음 달 말일까지 합니다.\n"
REVISED = CONTENT + "\n영수증은 원본을 제출합니다.\n"


def drain():
    return Worker("편집-시험", FakeEmbedder(), poll_seconds=0, sleep=lambda seconds: None).run_until_idle()


def test_a_new_markdown_document_is_created_edited_saved_indexed_and_edited_again():
    org = make_org("가상조직 편집 흐름")
    client, admin = admin_client(org, "boss")
    reader = make_user("reader")
    make_membership(org, reader, Role.MEMBER)
    root = Folder.objects.get(org=org, parent__isnull=True)

    created = send(client, "post", api_url(org, f"folders/{root.id}/documents/"), {"title": "가상 출장비 규정.md", "format": "md"})
    assert created.status_code == 201
    document = Document.objects.get(pk=body(created)["id"])
    assert document.lifecycle == "DRAFT"
    assert not allowed_documents(AccessScope(org_id=org.id, user_id=reader.id)).exists()  # 첫 저장 전에는 아무에게도 안 보인다

    opened = body(start_editing(client, org, document))
    autosaved = put_draft(
        client, org, document, draft_id=opened["draft"]["id"], base_version_id=None, lease_token=opened["lease"]["token"], content=CONTENT
    )
    assert autosaved.status_code == 200
    assert DocumentVersion.objects.filter(document=document).count() == 0  # 자동 저장은 새 버전을 만들지 않는다
    assert drain() == 0  # 색인할 것도 없다

    first = save(
        client, org, document, draft_id=opened["draft"]["id"], lease_token=opened["lease"]["token"],
        scope={"visibility": "ORG", "department_ids": []},
    )
    assert first.status_code == 202 and body(first)["job"]["status"] == "QUEUED"
    assert IndexJob.objects.get(document=document).status == "QUEUED"

    assert drain() == 1
    document.refresh_from_db()
    version = DocumentVersion.objects.get(document=document, version_no=1)
    assert document.active_version_id == version.id and version.status == "ACTIVE" and version.source == "EDITOR"
    chunk_text = " ".join(Chunk.objects.filter(document=document).values_list("text", flat=True))
    assert "출장비는 사전에 승인받아야 합니다." in chunk_text
    assert allowed_documents(AccessScope(org_id=org.id, user_id=reader.id)).filter(pk=document.pk).exists()

    # 같은 사람이 다시 편집해 저장한다: 새 임시 저장은 최신 버전 기준이고 REPLACE 작업이 색인된다.
    again = body(start_editing(client, org, document))
    assert again["latest_version"]["version_no"] == 1 and again["source_content"] == CONTENT
    put_draft(
        client, org, document, draft_id=again["draft"]["id"], base_version_id=again["draft"]["base_version_id"],
        lease_token=again["lease"]["token"], content=REVISED,
    )
    second = save(client, org, document, draft_id=again["draft"]["id"], lease_token=again["lease"]["token"])
    assert second.status_code == 202 and body(second)["job"]["kind"] == "REPLACE"
    assert drain() == 1
    document.refresh_from_db()
    assert DocumentVersion.objects.get(pk=document.active_version_id).version_no == 2
    assert "영수증은 원본을 제출합니다." in " ".join(Chunk.objects.filter(index_job=document.active_index_job_id).values_list("text", flat=True))

    # 저장한 파일을 뷰어가 정화 HTML로 보여 준다.
    view = logged_in_client("reader").get(doc_path(org, document, "view/content/"))
    assert view.status_code == 200 and "영수증은 원본을 제출합니다." in view.content.decode()
