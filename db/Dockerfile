# KnowledgeHub PG 이미지: pgvector(PG17) 위에 pg_bigm을 소스로 빌드한다(OPEN-03, 0단계 합격).
# 확장 3개 vector, pg_bigm, ltree를 쓴다. ltree는 이미지에 이미 든 contrib 모듈이다.
# 빌드 도구는 build 단계에만 두고 최종 이미지에는 넣지 않는다.
ARG PGVECTOR_TAG=1.0.0-pg17
ARG PG_BIGM_REF=v1.2-20261118
ARG PG_BIGM_SHA256=7bd01796351ade57f8faad1587be27cfaa0a5785f3d6cadc36631a4abaa0ec09

FROM pgvector/pgvector:${PGVECTOR_TAG} AS build
ARG PG_BIGM_REF
ARG PG_BIGM_SHA256
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential ca-certificates curl postgresql-server-dev-17 libicu-dev \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN curl -fsSL -o pg_bigm.tar.gz "https://github.com/pgbigm/pg_bigm/archive/refs/tags/${PG_BIGM_REF}.tar.gz" \
 && echo "${PG_BIGM_SHA256}  pg_bigm.tar.gz" | sha256sum -c - \
 && mkdir pg_bigm && tar xzf pg_bigm.tar.gz -C pg_bigm --strip-components=1 \
 && cd pg_bigm && make USE_PGXS=1 && make USE_PGXS=1 install DESTDIR=/out

FROM pgvector/pgvector:${PGVECTOR_TAG}
COPY --from=build /out/ /
# LIKE 가속(pg_bigm GIN)에는 shared_preload_libraries가 필요 없다.
