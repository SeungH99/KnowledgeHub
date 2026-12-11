"""질의 스모크(시스템 아키텍처 8.1 배포 스모크 "로그인, 시드 질의 1건", 기능정의서 OP01). 떠 있는 서버에 HTTP로 로그인하고 질문해 SSE를 `result`까지 읽는다.

PowerShell과 POSIX 모두 같은 명령이다: `docker compose exec -T backend python manage.py smoke_query`. 컨테이너 안에서 `DEMO_PASSWORD` 환경 변수의 비밀번호로
`admin-all`(기본)에 로그인한다(비밀번호를 인자로 받지 않는다). 기본은 가짜 문서 하나를 올려 색인될 때까지 기다린 뒤 첫 시드 질문(없으면 기본 질문)을 던지고, 끝나면(실패해도) 그 문서를 지워 방문자에게 보이는 중복 문서를 남기지 않는다(중단된 실행이 남긴 것도 시작 때 지운다).
기대한 `status`(기본 `answered`)가 아니거나 인용 위치가 없으면 비정상 종료한다. 공급자 4xx 설정 오류는 `evidence_only`로 떨어지므로 이 검사가 잡는다(아키텍처 4.2).
키 없는 환경에서는 가짜 생성 공급자(fixture 모드)가 답한다.
"""

import http.cookiejar
import json
import os
import time
import urllib.error
import urllib.request
import uuid

from django.core.management.base import BaseCommand, CommandError

DEFAULT_QUESTION = "발주 승인은 누가 하나요?"
SMOKE_TITLE = "스모크 구매 규정.md"
SMOKE_TEXT = "# 구매 규정\n\n구매 절차를 따른다.\n\n발주 승인은 구매팀장이 한다.\n"


class Session:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.csrf = None

    def request(self, method, path, body=None, headers=None, raw=None, timeout=30):
        headers = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if method != "GET" and self.csrf:
            headers["X-CSRFToken"] = self.csrf
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            return self.opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            return error
        except (urllib.error.URLError, OSError) as error:
            raise CommandError(f"cannot reach {self.base_url}: {type(error).__name__}") from None

    def json(self, response):
        return json.loads(response.read().decode())


class Command(BaseCommand):
    help = "Log in over HTTP, ask one question and read the SSE stream to the result."

    def add_arguments(self, parser):
        parser.add_argument("--base-url", default="http://127.0.0.1:8000")
        parser.add_argument("--username", default="admin-all")
        parser.add_argument("--question", default=None, help="비우면 첫 시드 질문, 없으면 기본 질문")
        parser.add_argument("--expect-status", default="answered", choices=["answered", "evidence_only", "withheld"])
        parser.add_argument("--skip-upload", action="store_true", help="문서를 올리지 않고 이미 있는 코퍼스에 묻는다")
        parser.add_argument("--index-timeout", type=int, default=120)

    def handle(self, *args, **options):
        password = os.environ.get("DEMO_PASSWORD", "")
        if not password.strip():
            raise CommandError("Set DEMO_PASSWORD (the password of the seeded account) before running smoke_query.")
        session = Session(options["base_url"])
        org_id = self.login(session, options["username"], password)
        base = f"/api/v1/organizations/{org_id}"
        if options["skip_upload"]:
            self.run_query(session, base, options)
            return
        # 스모크 문서는 ORG 공개라 방문자에게 보이고 검색을 오염시킨다. 올리기 전에 앞선 중단된 실행의 문서를 치우고, 끝나면(실패해도) 지운다.
        self.remove_smoke_documents(session, base)
        try:
            self.upload(session, base, options["index_timeout"])
            self.run_query(session, base, options)
        finally:
            self.remove_smoke_documents(session, base)

    def run_query(self, session, base, options):
        question = options["question"] or self.first_seed_question(session, base) or DEFAULT_QUESTION
        events = self.ask(session, base, question)
        self.verify_result(events, options["expect_status"])

    def remove_smoke_documents(self, session, base):
        """제목이 스모크 문서인 살아 있는 문서를 모두 지운다(소프트 삭제)."""
        page, ids = 1, []
        while page:
            listing = session.json(session.request("GET", f"{base}/documents/?page_size=100&page={page}"))
            ids += [item["id"] for item in listing["results"] if item["title"] == SMOKE_TITLE]
            page = listing.get("next")
        for document_id in ids:
            response = session.request("DELETE", f"{base}/documents/{document_id}/", headers={"Idempotency-Key": str(uuid.uuid4())})
            if response.status >= 300:
                raise CommandError(f"could not remove the smoke document (status {response.status})")
        if ids:
            self.stdout.write(f"removed {len(ids)} smoke document(s)")

    def login(self, session, username, password):
        session.csrf = session.json(session.request("GET", "/api/v1/auth/csrf/"))["csrf_token"]
        response = session.request("POST", "/api/v1/auth/login/", {"username": username, "password": password})
        if response.status != 200:
            raise CommandError(f"login failed with status {response.status}")
        organizations = session.json(response)["organizations"]
        if not organizations:
            raise CommandError("the account has no organization")
        session.csrf = session.json(session.request("GET", "/api/v1/auth/csrf/"))["csrf_token"]
        return organizations[0]["id"]

    def first_seed_question(self, session, base):
        results = session.json(session.request("GET", f"{base}/seed-questions/"))["results"]
        return results[0]["text"] if results else None

    def upload(self, session, base, timeout):
        root = session.json(session.request("GET", f"{base}/folders/"))["results"][0]["id"]
        content = SMOKE_TEXT.encode()
        headers = {"Idempotency-Key": str(uuid.uuid4())}
        created = session.request(
            "POST",
            f"{base}/upload-batches/",
            {
                "target_folder_id": root,
                "scope": {"visibility": "ORG", "department_ids": []},
                "items": [{"relative_path": SMOKE_TITLE, "size": len(content)}],
            },
            headers=headers,
        )
        if created.status != 201:
            raise CommandError(f"upload batch failed with status {created.status}")
        document_id = session.json(created)["documents"][0]["id"]
        boundary = uuid.uuid4().hex
        multipart = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"smoke.md\"\r\n"
            f"Content-Type: text/markdown\r\n\r\n"
        ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
        sent = session.request(
            "POST",
            f"{base}/documents/{document_id}/file/",
            raw=multipart,
            headers={"Idempotency-Key": str(uuid.uuid4()), "Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        if sent.status != 202:
            raise CommandError(f"file upload failed with status {sent.status}")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            jobs = session.json(session.request("GET", f"{base}/documents/{document_id}/jobs/"))["results"]
            if jobs and jobs[0]["status"] == "READY":
                self.stdout.write(f"indexed {SMOKE_TITLE}")
                return
            if jobs and jobs[0]["status"] == "FAILED":
                raise CommandError("the smoke document failed to index")
            time.sleep(1)
        raise CommandError("the smoke document was not indexed in time (is the worker running?)")

    def ask(self, session, base, question):
        started = time.monotonic()
        response = session.request("POST", f"{base}/queries/", {"question": question}, headers={"Accept": "text/event-stream"}, timeout=300)
        if response.status != 200:
            raise CommandError(f"query failed with status {response.status}")
        if not response.headers.get("Content-Type", "").startswith("text/event-stream"):
            raise CommandError(f"unexpected content type {response.headers.get('Content-Type')}")
        events, name = [], None
        for raw in response:
            line = raw.decode().rstrip("\n")
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: ") and name:
                data = json.loads(line[len("data: ") :])
                events.append((name, data))
                detail = data.get("stage") or data.get("status") or data.get("code") or "ok"
                self.stdout.write(f"[{time.monotonic() - started:6.2f}s] {name} {detail}")
                if name in ("result", "error"):
                    break
        return events

    def verify_result(self, events, expect_status):
        names = [name for name, _ in events]
        if names[:1] != ["turn"] or names[-1:] != ["result"]:
            raise CommandError(f"expected the stream to start with turn and end with result, got {names}")
        result = events[-1][1]
        if result["status"] != expect_status:
            raise CommandError(f"expected status {expect_status}, got {result['status']} ({result['reason']})")
        if expect_status == "answered":
            if names[1:-1] != ["stage", "stage", "stage"]:
                raise CommandError(f"expected three stage events, got {names}")
            citation = result["citations"][0] if result["citations"] else None
            if not citation or not citation.get("location_label"):
                raise CommandError("the answer has no citation with a location")
            self.stdout.write(f"citation {citation['document']['title']} {citation['location_label']}")
        self.stdout.write(self.style.SUCCESS(f"OK {result['status']} {result['reason']}"))
