FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
EXPOSE 8000

# 로컬 실행과 테스트용.
FROM base AS dev

COPY requirements-dev.txt ./
RUN python -m pip install --no-cache-dir -r requirements-dev.txt
COPY . .
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000", "--noreload"]

# 운영용. 개발 의존성과 테스트 코드를 넣지 않고 root가 아닌 사용자로 gunicorn을 실행한다.
FROM base AS prod

RUN useradd --no-create-home --uid 10001 app
# 업로드 원본 저장소(compose 볼륨이 붙는 경로). 처음 붙는 볼륨은 이미지의 이 디렉터리 소유자를 물려받는다.
RUN mkdir -p /data/originals && chown app:app /data/originals
# 실행에 필요한 것만 복사한다. Django 앱을 새로 만들면 여기에 한 줄을 추가한다.
# 색인 워커(manage.py run_index_worker)도 같은 이미지다. 워커 코드(library/indexing, library/embeddings, library/management)와 파싱 자식 프로세스
# (python -m library.indexing.parse_child, 작업 디렉터리 /app)는 아래 COPY library 안에 들어 있어 따로 복사할 것이 없다. 시험용 처리 함수(tests/)는 넣지 않는다.
COPY manage.py ./
COPY config ./config
COPY organizations ./organizations
COPY library ./library
COPY search ./search
COPY answers ./answers
COPY conversations ./conversations
COPY evaluation ./evaluation
COPY idempotency ./idempotency
USER app
# 워커 수는 WEB_CONCURRENCY 환경 변수로 정한다(없으면 1). 컨테이너에 mem_limit은 걸지 않는다(2026-12-09 사용자 결정).
# 질의는 SSE로 길게 열려 있고(요청 스레드) 처리 스레드를 따로 둔다. 그래서 gthread 워커이고 질의 하나가 스레드 2개를 쓴다(시스템 아키텍처 8.1, OPEN-05).
# --timeout과 --graceful-timeout은 질의 처리 마감(config/limits.py QUERY_DEADLINE_SECONDS)보다 길어야 한다. 값은 GUNICORN_TIMEOUT_SECONDS·GUNICORN_THREADS와 같다(시험이 지킨다).
# 하트비트 파일은 tmpfs인 /dev/shm에 둔다. 제어 소켓은 홈 디렉터리가 없어 쓰지 않는다.
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", "--threads", "8", "--timeout", "240", "--graceful-timeout", "240", "--worker-tmp-dir", "/dev/shm", "--no-control-socket"]
