"""임베딩(시스템 아키텍처 7절, OPEN-02). 공급자는 Voyage AI `voyage-4`, 차원 1024다(사용자 결정 2026-12-10)."""

# ChunkEmbedding.embedding의 차원이고 마이그레이션 library/0004가 이 값을 고정했다. 바꾸면 새 마이그레이션과 전 코퍼스 재임베딩이 필요하다.
DIMENSIONS = 1024
