"""같은 오리진 /api/v1/ 프록시 뒤의 CSRF Origin 검사.

브라우저는 http://127.0.0.1:3300(Next)에 요청하고, Next 프록시가 Host를 kh-backend:8000으로 바꿔 Django에 넘긴다.
Origin은 그대로라 Host와 달라지므로 Django는 CSRF_TRUSTED_ORIGINS에 든 Origin만 통과시킨다.
"""

import runpy
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, override_settings

FRONTEND_ORIGIN = "http://127.0.0.1:3300"
PROXIED_HOST = "kh-backend:8000"
TOKEN = "a" * 32  # 마스크 없는 32자 토큰은 쿠키와 헤더가 같으면 통과한다.


def post_through_proxy(origin):
    client = Client(enforce_csrf_checks=True)
    client.cookies["csrftoken"] = TOKEN
    return client.post(
        "/echo/",
        HTTP_HOST=PROXIED_HOST,
        HTTP_ORIGIN=origin,
        HTTP_X_CSRFTOKEN=TOKEN,
        secure=False,
    )


@override_settings(ROOT_URLCONF="tests.csrf_urls", ALLOWED_HOSTS=["kh-backend"], CSRF_TRUSTED_ORIGINS=[])
def test_proxied_post_is_rejected_when_the_frontend_origin_is_not_trusted():
    assert post_through_proxy(FRONTEND_ORIGIN).status_code == 403


@override_settings(
    ROOT_URLCONF="tests.csrf_urls", ALLOWED_HOSTS=["kh-backend"], CSRF_TRUSTED_ORIGINS=[FRONTEND_ORIGIN]
)
def test_proxied_post_passes_when_the_frontend_origin_is_trusted():
    response = post_through_proxy(FRONTEND_ORIGIN)

    assert response.status_code == 200
    assert response.content == b"posted"


@override_settings(
    ROOT_URLCONF="tests.csrf_urls", ALLOWED_HOSTS=["kh-backend"], CSRF_TRUSTED_ORIGINS=[FRONTEND_ORIGIN]
)
def test_a_different_origin_is_still_rejected():
    assert post_through_proxy("http://evil.example:3300").status_code == 403


def test_compose_environment_trusts_the_local_frontend_origins():
    # compose.yaml이 DJANGO_CSRF_TRUSTED_ORIGINS 기본값으로 로컬 프런트엔드 주소를 준다(Compose 컨테이너 안에서 도는 시험).
    from django.conf import settings

    assert "http://127.0.0.1:3300" in settings.CSRF_TRUSTED_ORIGINS
    assert "http://localhost:3300" in settings.CSRF_TRUSTED_ORIGINS


@pytest.mark.parametrize("value", ["*", "http://*.example.com", "http://127.0.0.1:3300,*"])
def test_wildcard_trusted_origins_are_still_refused(monkeypatch, value):
    import config

    monkeypatch.setenv("DJANGO_CSRF_TRUSTED_ORIGINS", value)

    with pytest.raises(ImproperlyConfigured):
        runpy.run_path(str(Path(config.__file__).parent / "settings.py"))
