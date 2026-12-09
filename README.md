# KnowledgeHub AI

사내 가상 문서(구매 규정, 업무 매뉴얼)에 한국어로 질문하면, 질문한 사람이 열람할 수 있는 문서의 근거 위치(쪽, 절, 표 행, 슬라이드)만 인용해 답변하는 서비스입니다. FullStack 포트폴리오의 두 번째 서비스이며, 데이터는 모두 가상입니다.

- 백엔드: Django 5.2, Django REST Framework, PostgreSQL 17(pgvector, pg_bigm, ltree)
- 프런트엔드: Next.js, TypeScript, Tailwind CSS, shadcn/ui, Lucide
- 실행: Docker Compose

구현은 GitHub 이슈 순서로 진행합니다. 지금은 저장소 뼈대 단계(이슈 1)라서 화면은 첫 화면 한 장이고, API는 상태 확인(`/api/v1/health/`)뿐입니다.

## 로컬에서 실행하기

필요한 것은 Docker(Compose v2)와 Git입니다. Python과 Node.js는 컨테이너 안에서 돌아서 따로 설치하지 않아도 됩니다.

```bash
git clone https://github.com/SeungH99/KnowledgeHub.git
cd KnowledgeHub
cp .env.example .env
docker compose up --build --detach --wait --wait-timeout 300
```

처음에는 PG 이미지를 빌드하면서 pg_bigm을 소스에서 컴파일하므로 몇 분 걸립니다. `--wait`가 끝나면 네 서비스가 모두 준비된 것입니다. 데이터베이스가 뜬 뒤 `migrate` 서비스가 마이그레이션을 적용하고(확장 3개 `vector`, `pg_bigm`, `ltree`를 `CREATE EXTENSION`으로 켭니다), 그다음에 백엔드와 프런트엔드가 시작합니다.

| 주소 | 내용 |
| --- | --- |
| http://127.0.0.1:3300/ | 프런트엔드 첫 화면 |
| http://127.0.0.1:3300/api/v1/health/ready/ | 프런트엔드를 거친 백엔드 준비 확인(같은 오리진) |
| http://127.0.0.1:8300/api/v1/health/ready/ | 백엔드 직접 호출 |

준비 확인(`GET /api/v1/health/ready/`)은 DB 연결, 미적용 마이그레이션 없음, 확장 3개 존재를 확인합니다. 하나라도 어긋나면 503이고, 본문 `checks`에 어느 쪽이 문제인지 나옵니다. 정상일 때는 이렇게 나옵니다.

```json
{"status": "ok", "checks": {"database": "ok", "migrations": "ok", "extensions": {"missing": []}}}
```

`GET /api/v1/health/live/`는 DB를 보지 않는 생존 확인입니다.

멈추려면 `docker compose down`, 데이터베이스 볼륨까지 지우려면 `docker compose down --volumes`입니다.

### 포트

호스트 포트는 `.env`의 `KH_FRONTEND_PORT`(기본 3300)와 `KH_BACKEND_PORT`(기본 8300)로 바꿉니다. 둘 다 `127.0.0.1`에만 열립니다. 같은 PC에서 SmartFlow ERP Compose(3000, 3100, 80, 443, 8080, 8443)와 함께 띄워도 겹치지 않게 골랐습니다. 데이터베이스 포트는 호스트에 열지 않습니다. 프런트엔드 포트를 바꾸면 `.env`의 `DJANGO_CSRF_TRUSTED_ORIGINS`도 같은 포트로 바꿉니다. 프런트엔드가 `/api/v1/`을 백엔드로 프록시할 때 Host가 `kh-backend:8000`으로 바뀌어서, 브라우저 주소를 신뢰 Origin으로 두지 않으면 POST가 CSRF 검사에서 막힙니다.

`.env.example`의 값은 로컬 전용 가상 값입니다. `.env`는 Git에 올라가지 않습니다. 실제 비밀값을 넣어 공유하지 않습니다.

## 테스트

스택을 띄운 상태에서 실행합니다.

```bash
# 백엔드 테스트(pytest). 테스트용 DB를 새로 만들고 마이그레이션을 적용한 뒤 돕니다.
docker compose exec backend pytest

# 마이그레이션 누락 검사
docker compose exec backend python manage.py makemigrations --check --dry-run

# 프런트엔드(Node.js 24 이상이 필요합니다)
cd frontend
npm ci
npm test
npm run typecheck
npm run build
```

CI(`.github/workflows/ci.yml`)는 같은 검사를 돌립니다. 먼저 PG 이미지를 빌드하고, `docker compose up --wait` 뒤에 health ready 스모크를 확인합니다.

## 구성

```text
backend/    Django 프로젝트(config)와 앱 7개
            organizations, library, search, answers, conversations, evaluation, idempotency
            library 안 패키지 자리: folders, documents, formats, viewer, converters, upload_batch
db/         PostgreSQL 이미지(pgvector/pgvector:1.0.0-pg17 + pg_bigm v1.2-20261118 소스 빌드)
frontend/   Next.js 앱. DS 토큰은 src/design/tokens.json
compose.yaml, .github/workflows/ci.yml
```

- **처리 한도**: 업로드 크기, 구조 상한, 파싱 자식 프로세스 한도, 행 창, 편집기 JSON 상한은 `backend/config/limits.py` 한 곳에 있고 Django 설정으로 노출됩니다. 값은 `backend/tests/test_processing_limits.py`가 고정합니다.
- **PG 확장**: `backend/library/migrations/0001_extensions.py`가 `vector`, `pg_bigm`, `ltree`를 켭니다. pg_bigm이 든 `db/Dockerfile` 이미지에서만 마이그레이션이 통과합니다. 다른 PG 이미지로 바꾸면 안 됩니다.
- **서비스 별칭**: Compose 서비스는 네트워크 별칭 `kh-db`, `kh-backend`, `kh-frontend`를 가집니다. 이후 SmartFlow ERP와 같은 호스트의 앞단 Nginx에 붙을 때 이름이 겹치지 않게 하려는 것입니다.
- **메모리 한도**: 컨테이너에 `mem_limit`을 걸지 않습니다(2026-12-09 결정). 파싱 자식 프로세스의 `RLIMIT_AS`(512 MiB)와 벽시계 제한(60초)만 설정 값으로 둡니다.
- **프런트엔드 테마**: Tailwind 테마는 디자인 시스템 `tokens.json`에서 `npm run theme`으로 `src/app/tokens.css`를 만들어 씁니다. 토큰을 바꾸면 이 명령을 다시 실행해 결과를 함께 커밋해야 하고, 둘이 어긋나면 `npm test`가 실패합니다.
- **`/api/v1/` 프록시**: 프런트엔드(Next.js)가 `/api/v1/`을 백엔드로 넘깁니다. 목적지는 빌드할 때 굳으므로 Docker 이미지는 `BACKEND_INTERNAL_URL` 빌드 인자(기본 `http://kh-backend:8000`)를 씁니다. 로컬에서 `npm run dev`로 띄우면 기본값은 `http://127.0.0.1:8300`입니다.
