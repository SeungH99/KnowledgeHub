import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# 처리 한도 설정 값(config/limits.py). 정본은 시스템 아키텍처 5.9절이다.
from config.limits import *  # noqa: F401,F403
from answers.providers.backend import resolve_backend_name as resolve_generation_backend_name
from library.embeddings.backend import resolve_backend_name
from library.formats.names import parse_enabled_formats


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.getenv("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
if any("*" in host or host.startswith(".") for host in ALLOWED_HOSTS):
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must list exact hosts.")
if any("*" in origin for origin in CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured("DJANGO_CSRF_TRUSTED_ORIGINS must list exact origins.")

# 이 배포가 받는 형식(library/formats/registry.py의 이름, 쉼표 구분, 대소문자 무시). 1단계 기본은 pdf, md, txt다.
# 모르는 이름이 있으면 여기서 시작이 실패한다(요청마다 검증하지 않는다). 시스템 검사 library.E001이 설정 값을 다시 본다.
ENABLED_FORMATS = parse_enabled_formats(os.getenv("KH_ENABLED_FORMATS"))

# 업로드 원본의 비공개 저장소(로컬 볼륨의 내용 주소 파일, library/documents/storage.py). 컨테이너는 compose 볼륨을 이 경로에 붙인다.
ORIGINAL_STORAGE_ROOT = os.getenv("KH_ORIGINAL_STORAGE_ROOT", "/data/originals")

# 임베딩 백엔드(library/embeddings/backend.py): fake(결정적 가짜, 시험·CI·로컬 기본) 또는 voyage. 비워 두면 VOYAGE_API_KEY가 있을 때만 voyage다.
# 키는 환경 변수로만 주고 저장소와 로그에 넣지 않는다. Atlas 모델 API 키의 엔드포인트가 다르면(지역 범위 키) KH_EMBEDDING_ENDPOINT로 바꾼다.
VOYAGE_API_KEY = os.getenv("VOYAGE_API_KEY", "")
EMBEDDING_BACKEND = resolve_backend_name(os.getenv("KH_EMBEDDING_BACKEND", ""), VOYAGE_API_KEY)
# 근거 충분성 τ(config/limits.py)는 voyage-4로 잰 값이다. 보정하지 않은 가짜 임베더는 유사도가 훨씬 낮아 τ를 적용하면 모든 질의가 보류되므로, 가짜 백엔드에서는
# 값을 비운다(후보가 있으면 통과, search/sufficiency.py). voyage와 recorded 백엔드는 limits의 값을 그대로 쓴다(운영 규칙은 그대로다).
if EMBEDDING_BACKEND == "fake":
    EVIDENCE_TAU = None
EMBEDDING_ENDPOINT = os.getenv("KH_EMBEDDING_ENDPOINT", "https://ai.mongodb.com/v1/embeddings")
# recorded 백엔드가 재생하는 녹화 벡터 파일(library/embeddings/recorded.py). 기본은 저장소에 커밋하는 evaluation/recorded/embeddings.jsonl.gz다.
EMBEDDING_RECORDED_FILE = os.getenv("KH_EMBEDDING_RECORDED_FILE") or str(Path(__file__).resolve().parent.parent / "evaluation" / "recorded" / "embeddings.jsonl.gz")

# 생성 백엔드(answers/providers/backend.py): fake(결정적 가짜, 시험·CI·키 없는 fixture 모드의 기본) 또는 anthropic(공식 SDK, claude-sonnet-5-5).
# 비워 두면 ANTHROPIC_API_KEY가 있을 때만 anthropic이다. 키는 환경 변수로만 주고 저장소와 로그에 넣지 않는다.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
GENERATION_BACKEND = resolve_generation_backend_name(os.getenv("KH_GENERATION_BACKEND", ""), ANTHROPIC_API_KEY)
# 공개 시연의 생성 호출 스위치(아키텍처 8.1 기능 플래그). 0이면 모든 질의가 근거 전용이고 Claude 송신은 0회다.
GENERATION_ENABLED = os.getenv("KH_GENERATION_ENABLED", "1") == "1"
# 가짜 생성 공급자가 호출마다 기다리는 초(기본 0). 시연·스모크에서 단계 이벤트가 하나씩 도착하는 것을 눈으로 보려고 올린다. 시험은 0이다.
GENERATION_FAKE_DELAY_SECONDS = float(os.getenv("KH_FAKE_GENERATION_DELAY_SECONDS", "0") or "0")

# 색인 워커의 생존 표시 파일(워커가 반복마다 수정 시각을 갱신하고 compose 상태 확인이 읽는다).
INDEX_WORKER_LIVENESS_FILE = os.getenv("KH_WORKER_LIVENESS_FILE", "/tmp/kh-index-worker.alive")

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# 앱 7개(시스템 아키텍처 2절). 뷰어와 변환기는 앱이 아니라 library 안 패키지다.
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "organizations",
    "library",
    "search",
    "answers",
    "conversations",
    "evaluation",
    "idempotency",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "config.middleware.api_response_headers",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
AUTH_USER_MODEL = "organizations.User"
# 정적 파일을 서빙하지 않는 API 프로젝트라 쓰지 않는다. Django 시험용 실서버(live_server, 스모크 명령 시험)의 정적 파일 처리기가 값을 요구해서 둔다.
STATIC_URL = "/static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "UTC"
USE_TZ = True

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["POSTGRES_DB"],
        "USER": os.environ["POSTGRES_USER"],
        "PASSWORD": os.environ["POSTGRES_PASSWORD"],
        "HOST": os.environ["POSTGRES_HOST"],
        "PORT": os.environ["POSTGRES_PORT"],
        "OPTIONS": {"connect_timeout": 3},
    }
}

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = os.getenv("DJANGO_SECURE_COOKIES", "0") == "1"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_FAILURE_VIEW = "config.problems.csrf_failure"
SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS") or "0")
SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
# HTTP -> HTTPS 리다이렉트는 앞단 Nginx가 한다. HSTS preload는 약속하지 않는다.
SECURE_SSL_REDIRECT = False
SILENCED_SYSTEM_CHECKS = ["security.W008", "security.W021"]

# 공개 시연 로그인(POST /api/v1/auth/demo-login/)은 시연 배포에서만 켠다. 기본은 꺼짐이고, 꺼지면 경로가 404다.
DEMO_LOGIN_ENABLED = os.getenv("KH_DEMO_LOGIN_ENABLED", "0") == "1"
# 시연 방문 세션 수명(D7). 시연 로그인으로 만든 세션에만 적용한다.
DEMO_SESSION_SECONDS = 24 * 60 * 60

# 업무 쓰기 트랜잭션의 잠금 대기 제한(PostgreSQL lock_timeout 값). 넘으면 전체를 롤백하고 503 STORAGE_BUSY다.
WRITE_LOCK_TIMEOUT = "3s"

# 로그인과 시연 로그인의 IP당 요청 제한("횟수/단위", 단위는 sec, min, hour, day). 수치는 API 명세서에 OPEN-11로 남아 있어 잠정값이다.
# 기본값 10/min을 ERP 저장소의 게이트웨이가 로그인 제한에 옮겨 쓴다. 바꾸면 계약 시험(tests/test_edge_contract.py)과 그쪽을 함께 바꾼다.
THROTTLE_RATES = {
    "login": os.getenv("KH_LOGIN_RATE", "10/min"),
    "demo_login": os.getenv("KH_DEMO_LOGIN_RATE", "10/min"),
}
# 요청 제한의 IP 판정에서 X-Forwarded-For를 믿을 앞단 프록시 수. 0이면 REMOTE_ADDR만 쓴다(헤더를 위조해도 한도를 피하지 못한다).
# 앞단 Nginx 뒤에서는 1로 둔다.
NUM_PROXIES = int(os.getenv("KH_NUM_PROXIES", "0"))

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["organizations.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "EXCEPTION_HANDLER": "config.api_exceptions.handle_exception",
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "NUM_PROXIES": NUM_PROXIES,
    # DRF는 ?format=을 렌더러 선택(내용 협상)에 쓴다. 문서 목록의 형식 필터(?format=pdf)와 이름이 같아 404가 나므로 끈다.
    "URL_FORMAT_OVERRIDE": None,
}
