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
    assert response.json()["checks"]["database"] == "unavailable"


def test_ready_rejects_unsafe_methods(client):
    assert client.post(READY_URL).status_code == 405
