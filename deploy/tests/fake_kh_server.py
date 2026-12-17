"""deploy/smoke.sh 시험용 가짜 KH 서버(표준 라이브러리만 쓴다).

    python fake_kh_server.py <포트 파일> <방식>

포트 0으로 열고 실제 포트를 포트 파일에 적는다. 방식은 쉼표로 여러 개를 줄 수 있다.
  ok            기본: 확인이 모두 통과하는 KH 서버
  not_kh        ready 응답에 extensions가 없다(다른 서비스가 대신 응답하는 경우)
  ext_missing   ready가 503이고 pg_bigm이 없다고 한다
  login_fail    로그인이 403이다
  evidence_only 질의 결과 status가 evidence_only다
  withheld      질의 결과 status가 withheld다
  no_citation   answered인데 인용이 비어 있다
  chunk_404     인용 청크를 열 수 없다(404)
  file_404      원본 파일을 열 수 없다(404)
  no_seed       시드 질문이 없다
  dup_keys      한 줄 JSON에 같은 키가 둘 이상 있다(조직 2개, 시드 질문 2개). 첫 값을 써야 한다
  seeds=<N>     시드 질문이 N개다(질문 글은 "시드 질문 글 <순번>"이고 첫 질문은 기본 글이다)
  seq=<결과>+<결과>...  질문 순서별 질의 결과다. 결과는 <status>/<reason> 꼴이고 answered는 reason이 ok다.
                answered_nocite는 인용이 빈 answered다. answered_evidence_only는 인용은 비고 evidence에만 chunk_id가 있는 answered다.
                순서가 모자라면 마지막 결과를 되풀이하고, 목록에 없는 질문 글이 오면 evidence_only/UNKNOWN_QUESTION(인용 없음)을 낸다.
                seq 방식의 answered는 실제 서버처럼 reason이 null이고 answer가 blocks 객체이며 인용 항목이 실제 키를 모두 가진다.
                예: seeds=3,seq=evidence_only/CITATION_CHECK_FAILED+answered
모든 값은 가짜다. 요청 기록은 포트 파일 옆의 <포트 파일>.log에 한 줄씩 남긴다.
질의 POST는 QUESTION <글>과 KEYS <본문의 키 목록>을 남긴다.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT_FILE = sys.argv[1]
MODES = set(sys.argv[2].split(","))
PASSWORD = "fake-demo-password"
ORG = "org-fake-1"
FIRST_QUESTION = "발주 승인은 누가 하나요?"


def mode_value(prefix):
    for mode in MODES:
        if mode.startswith(prefix + "="):
            return mode.split("=", 1)[1]
    return None


def seed_texts():
    if "no_seed" in MODES:
        return []
    count = int(mode_value("seeds") or 1)
    texts = [FIRST_QUESTION] + [f"시드 질문 글 {number}" for number in range(2, count + 1)]
    if "dup_keys" in MODES:
        texts.append("둘째 질문은 쓰지 않는다")
    return texts


def citation_item():
    """실제 서버의 인용 항목(backend/conversations/citations.py public_citation)과 같은 키 순서다."""
    return {
        "id": "cit-1",
        "chunk_id": "chunk-1",
        "document": {"id": "doc-1", "title": "구매 규정"},
        "version": {"id": "ver-1", "version_no": 1},
        "locator": {"kind": "page", "page": 1},
        "location_label": "1쪽",
        "paragraphs": [1],
        "file_url": f"/api/v1/organizations/{ORG}/documents/doc-1/versions/ver-1/file/",
    }


def result_for(question):
    """질문 글에 해당하는 순번의 결과 본문을 돌려준다. seq가 없으면 방식 이름으로 정한다."""
    sequence = mode_value("seq")
    if sequence:
        items = sequence.split("+")
        texts = seed_texts()
        if question not in texts:
            return {"status": "evidence_only", "reason": "UNKNOWN_QUESTION", "answer": "가짜 답변", "citations": [], "evidence": []}
        item = items[min(texts.index(question), len(items) - 1)]
        status, _, reason = item.partition("/")
        if item.startswith("answered"):
            answer = {"blocks": [{"type": "paragraph", "text": "가짜 답변", "citation_ids": ["cit-1"]}]}
            cited = [] if item in ("answered_nocite", "answered_evidence_only") else [citation_item()]
            evidence = [citation_item()] if item == "answered_evidence_only" else []
            return {"status": "answered", "reason": None, "answer": answer, "citations": cited, "evidence": evidence}
        return {"status": status, "reason": reason or "fake", "answer": "가짜 답변", "citations": [], "evidence": []}
    status = "answered"
    if "evidence_only" in MODES:
        status = "evidence_only"
    if "withheld" in MODES:
        status = "withheld"
    citations = [] if "no_citation" in MODES else [{"id": "cit-1", "chunk_id": "chunk-1", "location_label": "1쪽"}]
    return {"status": status, "reason": "fake", "answer": "가짜 답변", "citations": citations, "evidence": []}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def record(self, text):
        with open(PORT_FILE + ".log", "a", encoding="utf-8") as handle:
            handle.write(text + "\n")

    def send(self, status, body=b"", content_type="application/json", headers=()):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def cookies(self):
        found = {}
        for part in self.headers.get("Cookie", "").split(";"):
            if "=" in part:
                key, value = part.strip().split("=", 1)
                found[key] = value
        return found

    def logged_in(self):
        return self.cookies().get("sessionid") == "fake-session"

    def body_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        self.record(f"GET {self.path}")
        path = self.path.split("?")[0]
        if path == "/api/v1/health/ready/":
            if "not_kh" in MODES:
                return self.send(200, {"status": "ok"})
            if "ext_missing" in MODES:
                return self.send(503, {"status": "unavailable", "checks": {"database": "ok", "migrations": "ok", "extensions": {"missing": ["pg_bigm"]}}})
            return self.send(200, {"status": "ok", "checks": {"database": "ok", "migrations": "ok", "extensions": {"missing": []}}})
        if path == "/healthz":
            return self.send(200, "ok", "text/plain")
        if path == "/login":
            return self.send(200, "<html>login</html>", "text/html")
        if path == "/api/v1/auth/csrf/":
            return self.send(200, {"csrf_token": "fake-csrf"}, headers=[("Set-Cookie", "csrftoken=fake-csrf; Path=/; HttpOnly")])
        if not self.logged_in():
            return self.send(401, {"code": "AUTH_REQUIRED"})
        if path == f"/api/v1/organizations/{ORG}/seed-questions/":
            results = [{"id": f"seed-{number}", "text": text} for number, text in enumerate(seed_texts(), start=1)]
            return self.send(200, {"results": results})
        if path == f"/api/v1/organizations/{ORG}/chunks/chunk-1/":
            if "chunk_404" in MODES:
                return self.send(404, {"code": "NOT_FOUND"})
            return self.send(
                200,
                {
                    "chunk_id": "chunk-1",
                    "location_label": "1쪽",
                    "blocks": [{"block_index": 0, "text": "발주 승인은 구매팀장이 한다."}],
                    "file_url": f"/api/v1/organizations/{ORG}/documents/doc-1/versions/ver-1/file/",
                },
            )
        if path == f"/api/v1/organizations/{ORG}/documents/doc-1/versions/ver-1/file/":
            if "file_404" in MODES:
                return self.send(404, {"code": "NOT_FOUND"})
            return self.send(200, "# 구매 규정\n", "text/markdown")
        return self.send(404, {"code": "NOT_FOUND"})

    def do_POST(self):
        path = self.path
        data = self.body_json()
        self.record(f"POST {path} origin={self.headers.get('Origin', '')} csrf={self.headers.get('X-CSRFToken', '')}")
        if path == "/api/v1/auth/login/":
            ok = (
                "login_fail" not in MODES
                and data.get("password") == PASSWORD
                and self.headers.get("X-CSRFToken") == "fake-csrf"
                and self.cookies().get("csrftoken") == "fake-csrf"
                and bool(self.headers.get("Origin"))
            )
            if not ok:
                return self.send(403, {"code": "AUTH_REQUIRED"})
            body = {"user_id": "1", "user": {"display_name": "가상 관리자"}, "organizations": [{"id": ORG, "name": "가상조직", "role": "ADMIN", "admin_scope": None}]}
            if "dup_keys" in MODES:
                body["organizations"].append({"id": "org-fake-2", "name": "둘째 조직", "role": "ADMIN", "admin_scope": None})
            return self.send(200, body, headers=[("Set-Cookie", "sessionid=fake-session; Path=/; HttpOnly")])
        if path == f"/api/v1/organizations/{ORG}/queries/":
            if not self.logged_in() or self.headers.get("X-CSRFToken") != "fake-csrf":
                return self.send(403, {"code": "CSRF_FAILED"})
            self.record(f"QUESTION {data.get('question', '')}")
            self.record(f"KEYS {' '.join(sorted(data))}")
            result = result_for(data.get("question", ""))
            events = [("turn", {"turn_id": "t1"}), ("stage", {"stage": "search"}), ("stage", {"stage": "verify"}), ("stage", {"stage": "answer"}), ("result", result)]
            text = "".join(f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n" for name, payload in events)
            return self.send(200, text, "text/event-stream; charset=utf-8")
        return self.send(404, {"code": "NOT_FOUND"})


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
with open(PORT_FILE, "w", encoding="utf-8") as handle:
    handle.write(str(server.server_address[1]))
server.serve_forever()
