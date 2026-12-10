"""묶음 올리기 전체 흐름(KH02, 확장 D31): 묶음 등록 -> 파일 하나씩 -> 실패한 파일만 다시 -> 요약 -> 취소. HTTP로만 확인한다."""

import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from library.documents.models import Document, IndexJob
from library.folders.models import Folder
from tests.api_client import body
from tests.document_api import admin_client, api_url, send
from tests.factories import make_org

pytestmark = pytest.mark.django_db


def test_a_folder_upload_survives_one_failed_file_a_resend_a_replay_and_a_cancel():
    org = make_org("가상조직")
    client, _ = admin_client(org, "boss")
    root = Folder.objects.get(org=org, parent__isnull=True)

    created = body(
        send(
            client,
            "post",
            api_url(org, "upload-batches/"),
            {
                "target_folder_id": str(root.id),
                "scope": {"visibility": "ORG", "department_ids": []},
                "items": [
                    {"relative_path": "구매 규정/승인.md", "size": 30},
                    {"relative_path": "구매 규정/한도.md", "size": 30},
                    {"relative_path": "구매 규정/초안/메모.txt", "size": 30},
                    {"relative_path": "구매 규정/양식.hwp", "size": 30},
                ],
            },
        )
    )
    batch_url = api_url(org, f"upload-batches/{created['id']}/")
    documents = {entry["relative_path"]: entry["id"] for entry in created["documents"]}
    assert len(documents) == 3 and [s["reason"] for s in created["skipped"]] == ["FILE_UNSUPPORTED_TYPE"]
    assert {(f["name"]) for f in Folder.objects.filter(org=org).values("name")} >= {"구매 규정", "초안"}

    def upload(path, content, name, key=None):
        return send(
            client, "post", api_url(org, f"documents/{documents[path]}/file/"), {"file": SimpleUploadedFile(name, content)},
            multipart=True, **({"key": key} if key else {}),
        )

    # 하나가 실패해도(형식 불일치 내용) 나머지는 그대로 올라간다.
    key = uuid.uuid4()
    first = upload("구매 규정/승인.md", "# 승인 절차".encode(), "승인.md", key)
    bad = upload("구매 규정/한도.md", b"%PDF-1.4 not markdown", "한도.md")
    assert (first.status_code, bad.status_code) == (202, 415)
    assert body(bad)["next_action"] == "REPLACE_FILE"

    # 응답을 잃은 첫 파일은 키로 결과를 확인하고, 같은 키 재전송은 202를 그대로 재생하며 작업은 늘지 않는다.
    found = body(client.get(api_url(org, f"jobs/?idempotency_key={key}")))
    assert [item["id"] for item in found["results"]] == [body(first)["job"]["id"]]
    replay = upload("구매 규정/승인.md", "# 승인 절차".encode(), "승인.md", key)
    assert (replay.status_code, body(replay)) == (202, body(first))
    assert IndexJob.objects.count() == 1

    # 실패한 파일만 다시 보낸다.
    assert upload("구매 규정/한도.md", "# 한도".encode(), "한도.md").status_code == 202

    summary = body(client.get(batch_url))
    stages = {f["title"]: f["stage"] for f in summary["files"]}
    assert stages == {"승인.md": "QUEUED", "한도.md": "QUEUED", "메모.txt": "UPLOAD_PENDING"}
    assert {f["name"]: (f["done"], f["in_progress"], f["failed"]) for f in summary["folders"]} == {"구매 규정": (0, 2, 0), "초안": (0, 1, 0)}
    assert summary["skipped"] == created["skipped"]

    # 남은 전송을 취소하면 대기가 0이 되고 올라간 파일과 폴더는 남는다.
    cancelled = send(client, "post", api_url(org, f"upload-batches/{created['id']}/cancel/"), None)
    assert cancelled.status_code == 200 and body(cancelled)["status"] == "CANCELLED"
    assert not Document.objects.filter(upload_batch_id=created["id"], lifecycle="UPLOAD_PENDING").exists()
    assert Document.objects.filter(upload_batch_id=created["id"], lifecycle="READY").count() == 2
    assert Folder.objects.filter(org=org, name="초안", deleted_at__isnull=True).exists()
    late = upload("구매 규정/초안/메모.txt", "# 늦게 온 파일".encode(), "메모.txt")
    assert late.status_code == 404
    assert IndexJob.objects.count() == 2
    assert body(client.get(batch_url))["status"] == "CANCELLED"
