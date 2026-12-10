import pytest
from django.db import OperationalError, connection
from django.db.migrations.recorder import MigrationRecorder

READY_URL = "/api/v1/health/ready/"
EXTENSIONS = ["vector", "pg_bigm", "ltree"]


def test_live_returns_ok_without_database(client):
    response = client.get("/api/v1/health/live/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_ready_returns_200_when_database_migrations_and_extensions_are_fine(client):
    response = client.get(READY_URL)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"] == {
        "database": "ok",
        "migrations": "ok",
        "extensions": {"missing": []},
    }


@pytest.mark.django_db
@pytest.mark.parametrize("extension", EXTENSIONS)
def test_ready_returns_503_when_one_extension_is_missing(client, extension):
    with connection.cursor() as cursor:
        # 테스트 트랜잭션 안의 DDL이라 테스트가 끝나면 되돌아간다.
        # 폴더 표가 ltree 타입과 GiST 연산자 클래스에 의존하므로 확장을 지우기 전에 먼저 치운다(DROP EXTENSION CASCADE는 PG가 내부 오류를 낸다).
        # 문서 표의 복합 FK가 폴더 표를 가리키므로 CASCADE로 그 제약만 함께 치운다(표는 남는다).
        cursor.execute("DROP TABLE library_folderdepartment, library_folder CASCADE")
        # 임베딩 표의 vector(1024) 열이 vector 타입에 의존하므로(이슈 6) 그 표도 먼저 치운다.
        cursor.execute("DROP TABLE library_chunkembedding")
        # 청크 본문의 키워드 색인(gin_bigm_ops, 이슈 7)이 pg_bigm 연산자 클래스에 의존하므로 그 색인도 먼저 치운다.
        cursor.execute("DROP INDEX chunk_text_bigm_idx")
        cursor.execute(f'DROP EXTENSION "{extension}"')

    response = client.get(READY_URL)

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["checks"]["extensions"] == {"missing": [extension]}
    assert body["checks"]["database"] == "ok"


@pytest.mark.django_db
def test_ready_returns_503_when_a_migration_is_unapplied(client):
    MigrationRecorder.Migration.objects.filter(app="library").delete()

    response = client.get(READY_URL)

    assert response.status_code == 503
    assert response.json()["checks"]["migrations"] == "unapplied"


@pytest.mark.django_db
def test_ready_returns_503_when_database_is_unreachable(client, monkeypatch):
    def fail(*args, **kwargs):
        raise OperationalError("connection refused")

    monkeypatch.setattr(connection, "cursor", fail)

    response = client.get(READY_URL)

    assert response.status_code == 503
    # DB를 못 읽으면 나머지 점검은 하지 못한 것이다. 확장이 모두 있다고 오해하게 하지 않으려고 모양을 문자열로 통일한다.
    assert response.json()["checks"] == {
        "database": "unavailable",
        "migrations": "unknown",
        "extensions": "unknown",
    }


def test_ready_rejects_unsafe_methods(client):
    assert client.post(READY_URL).status_code == 405
