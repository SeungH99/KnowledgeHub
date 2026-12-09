"""CSRF를 실제로 검사하는 시험 클라이언트와 로그인 도우미."""

import json

from django.conf import settings
from django.test import Client

PASSWORD = "local-test-password-1"


def new_client():
    return Client(enforce_csrf_checks=True)


def csrf_token(client):
    response = client.get("/api/v1/auth/csrf/")
    assert response.status_code == 200
    return json.loads(response.content)["csrf_token"]


def post(client, path, data=None, token=None, **extra):
    headers = {"HTTP_X_CSRFTOKEN": token} if token else {}
    return client.post(path, data=data, content_type="application/json", **headers, **extra)


def login(client, username, password=PASSWORD, token=None):
    token = token or csrf_token(client)
    return post(client, "/api/v1/auth/login/", {"username": username, "password": password}, token)


def logged_in_client(username):
    client = new_client()
    assert login(client, username).status_code == 200
    return client


def body(response):
    return json.loads(response.content)


def session_key(client):
    return client.cookies[settings.SESSION_COOKIE_NAME].value
