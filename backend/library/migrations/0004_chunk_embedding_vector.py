import pgvector.django.vector
from django.db import migrations


class Migration(migrations.Migration):
    """ChunkEmbedding.embedding: vector(1024)(OPEN-02, Voyage AI voyage-4, 사용자 결정 2026-12-10).

    이 열이 생기기 전에는 ChunkEmbedding을 쓰는 코드가 없어서 표가 비어 있다. 영벡터 기본값은 AddField가 열을 NOT NULL로 더하는 동안에만
    쓰고 바로 버린다(preserve_default=False). 벡터 인덱스는 두지 않는다(정확 검색, OPEN-04).
    """

    dependencies = [
        ("library", "0003_documents"),
    ]

    operations = [
        migrations.AddField(
            model_name="chunkembedding",
            name="embedding",
            field=pgvector.django.vector.VectorField(dimensions=1024, default=[0.0] * 1024),
            preserve_default=False,
        ),
    ]
