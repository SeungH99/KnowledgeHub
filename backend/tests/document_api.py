"""문서·묶음 API 시험의 공통 도우미: CSRF와 멱등 키를 붙여 보내는 요청 함수, 로그인한 관리자 클라이언트."""

import json
import uuid

from tests.api_client import csrf_token, logged_in_client
from tests.factories import make_admin


def api_url(org, path):
    return f"/api/v1/organizations/{org.id}/{path}"


def send(client, method, url, data=None, key="new", token=None, multipart=False):
    """CSRF 헤더와 Idempotency-Key를 붙여 보낸다. key="new"면 새 UUIDv4, None이면 헤더를 빼고, 값이 있으면 그 값을 쓴다."""
    headers = {"HTTP_X_CSRFTOKEN": token or csrf_token(client)}
    if key == "new":
        key = uuid.uuid4()
    if key is not None:
        headers["HTTP_IDEMPOTENCY_KEY"] = str(key)
    if multipart:
        return getattr(client, method)(url, data=data, **headers)
    payload = json.dumps(data) if data is not None else None
    return getattr(client, method)(url, data=payload, content_type="application/json", **headers)


def admin_client(org, username, *departments):
    """관리 범위가 있는 ADMIN으로 로그인한 클라이언트. 부서를 주지 않으면 ORG_ALL이다."""
    membership = make_admin(org, *departments, username=username) if departments else make_admin(org, username=username)
    return logged_in_client(username), membership
