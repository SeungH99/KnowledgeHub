from django.db import migrations

# Django의 GinIndex는 표현식에 연산자 클래스를 붙이는 SQL을 만들지 못한다(`(LOWER("text") gin_bigm_ops)`로 감싸 문법 오류).
# 질의는 `lower(text) LIKE lower(패턴)`이라(search/hybrid.py) 색인도 lower(text)에 건다. 대소문자를 가리지 않는 한국어·영문 혼합 검색이다.


class Migration(migrations.Migration):
    dependencies = [
        ("library", "0005_chunk_text_bigm_index"),
    ]

    operations = [
        migrations.RemoveIndex(model_name="chunk", name="chunk_text_bigm_idx"),
        migrations.RunSQL(
            sql="CREATE INDEX chunk_text_bigm_idx ON library_chunk USING gin (lower(text) gin_bigm_ops)",
            reverse_sql="DROP INDEX chunk_text_bigm_idx",
        ),
    ]
