from django.contrib.postgres.operations import CreateExtension
from django.db import migrations


class Migration(migrations.Migration):
    """PG 이미지에 든 확장 3개를 켠다(OPEN-03). 폴더 경로(ltree), 키워드 검색(pg_bigm), 벡터 검색(pgvector)이 library 소유 테이블에 쓰인다.

    pg_bigm은 db/Dockerfile이 소스 빌드로 넣은 확장이다. 다른 PG 이미지에서는 이 마이그레이션이 실패한다.
    """

    dependencies = []

    operations = [
        CreateExtension("vector"),
        CreateExtension("pg_bigm"),
        CreateExtension("ltree"),
    ]
