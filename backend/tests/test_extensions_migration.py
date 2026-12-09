import pytest
from django.db import connection


@pytest.mark.django_db
def test_migrations_create_the_three_extensions_on_an_empty_database():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT extname FROM pg_extension WHERE extname IN ('vector', 'pg_bigm', 'ltree') ORDER BY extname"
        )
        names = [row[0] for row in cursor.fetchall()]

    assert names == ["ltree", "pg_bigm", "vector"]
