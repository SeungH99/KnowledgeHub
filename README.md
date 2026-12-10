# KnowledgeHub AI

사내 가상 문서(구매 규정, 업무 매뉴얼)에 한국어로 질문하면, 질문한 사람이 열람할 수 있는 문서의 근거 위치(쪽, 절, 표 행, 슬라이드)만 인용해 답변하는 서비스입니다. FullStack 포트폴리오의 두 번째 서비스이며, 데이터는 모두 가상입니다.

- 백엔드: Django 5.2, Django REST Framework, PostgreSQL 17(pgvector, pg_bigm, ltree)
- 프런트엔드: Next.js, TypeScript, Tailwind CSS, shadcn/ui, Lucide
- 실행: Docker Compose

구현은 GitHub 이슈 순서로 진행합니다. 지금은 문서·업로드 접수(이슈 5)까지 구현했습니다. 화면은 첫 화면 한 장이고, API는 상태 확인(`/api/v1/health/`), 인증(`/api/v1/auth/`), 폴더·형식·문서·업로드·작업(`/api/v1/organizations/{org_id}/`)입니다.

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

### 인증과 가상 계정

세션 쿠키와 CSRF로 로그인합니다. 변경 요청은 `X-CSRFToken` 헤더가 필요하고, 토큰은 `GET /api/v1/auth/csrf/`로 받습니다.

| 경로 | 내용 |
| --- | --- |
| `GET /api/v1/auth/csrf/` | CSRF 토큰 |
| `POST /api/v1/auth/login/` | `username`, `password`. 성공하면 세션 ID와 CSRF 토큰이 바뀝니다. 실패는 계정 존재를 알리지 않는 401 |
| `GET /api/v1/auth/session/` | 로그인한 사용자와 유효한 소속 조직·역할(철회된 소속은 빠집니다) |
| `POST /api/v1/auth/logout/` | 204. 서버 세션 삭제 |
| `POST /api/v1/auth/demo-login/` | 체험 계정 로그인. `KH_DEMO_LOGIN_ENABLED=1`인 배포에서만 있고 꺼져 있으면 404입니다. 기본은 꺼짐. 비밀번호가 없는(`set_unusable_password`) 체험 계정만 들어옵니다 |

오류는 RFC 9457 `application/problem+json`이고 모든 응답에 `X-Request-ID`가 있습니다. 로그인과 시연 로그인은 IP당 요청 제한이 있고(기본 분당 10회, `KH_LOGIN_RATE`·`KH_DEMO_LOGIN_RATE`), 넘으면 429 `RATE_LIMITED`와 `Retry-After` 헤더로 답합니다. 앞단 프록시 뒤에서는 `KH_NUM_PROXIES`를 프록시 수로 맞춥니다(기본 0은 `X-Forwarded-For`를 믿지 않습니다). 조직 업무 API(`/api/v1/organizations/{org_id}/...`)는 다른 조직, 없는 조직, 철회된 멤버십을 모두 같은 404로 답하고, 같은 조직에서 역할이 모자라면 403 `ROLE_REQUIRED`입니다.

### 폴더 API

조직 업무 경로 `/api/v1/organizations/{org_id}/folders/` 아래입니다. 읽기와 쓰기 모두 `ADMIN`만 쓸 수 있고(`MEMBER`·`DEMO`의 폴더 가시성은 이슈 7에서 추가됩니다) 쓰기는 `Idempotency-Key`(UUIDv4) 헤더가 필수입니다.

| 경로 | 내용 |
| --- | --- |
| `GET folders/` | 선택 `parent_id`. 없으면 조직 루트 폴더 하나, 있으면 그 폴더의 직접 하위. 쪽 번호 목록(`page`, `page_size`). 없는·지운·다른 조직 `parent_id`는 빈 목록과 같은 응답 |
| `POST folders/` | `parent_id`, `name`, 선택 `default_scope`(`{"visibility": "ORG" \| "DEPARTMENTS", "department_ids": []}`). 201 |
| `PATCH folders/{id}/` | `name` 또는 `default_scope` 중 하나. 이름을 바꿔도 내부 경로는 그대로. `default_scope`는 `ORG_ALL`만 |
| `POST folders/{id}/move/` | `new_parent_id`. `ORG_ALL`만. 자기 자신이나 하위로는 400 |
| `DELETE folders/{id}/` | 빈 폴더만 소프트 삭제. `ORG_ALL`만. 하위가 있으면 409 `FOLDER_NOT_EMPTY`와 `child_folder_count`, `document_count` |

`ADMIN`의 관리 범위(`AdminScope`)에 따라 `ORG_ALL`은 모두 할 수 있고, `DEPARTMENT` 관리자는 폴더 만들기와 자기가 만든 폴더 이름 바꾸기만 합니다(나머지는 403 `ROLE_REQUIRED`). 관리 범위 밖의 열람 범위를 고르면 403 `SCOPE_NOT_ALLOWED`, 같은 부모 아래 같은 이름이면 409 `FOLDER_NAME_CONFLICT`입니다. 조직마다 루트 폴더 하나가 조직을 만들 때 생깁니다. 루트 이름은 조직 이름을 폴더 이름 규칙(`/`는 `-`, 제어·서식 문자 제거, 200자)에 맞춘 값이고 만들 때 한 번 정해져 조직 이름을 바꿔도 따라가지 않습니다(루트는 이름 바꾸기·옮기기·지우기가 막혀 있습니다). 폴더 경로는 PostgreSQL `ltree`이고 라벨은 폴더 id의 `uuid.hex`입니다. 옮기기·지우기는 조직 단위 advisory lock을 먼저 잡고, 만들기는 부모 행을 `FOR UPDATE`로 잠급니다(잠금 순서는 `Docs/시스템 아키텍처.md` 6.1절). 하위 3,700행 이동 시간은 `docker compose exec backend pytest tests/test_folder_move_subtree_timing.py -s`로 출력됩니다(시간 한도를 거는 시험은 아닙니다).

가상 조직과 계정은 관리 명령으로 만듭니다(`.env`의 `DEMO_PASSWORD`가 관리자와 멤버의 비밀번호가 됩니다. 몇 번 실행해도 같습니다). `.env.example`의 `DEMO_PASSWORD`는 공개된 예제 값이라 `DJANGO_DEBUG=1`이고 `KH_DEMO_LOGIN_ENABLED=0`인 로컬에서만 받습니다. 기본 설정(`DJANGO_DEBUG=0`)에서는 `.env`의 `DEMO_PASSWORD`를 다른 값으로 바꾼 뒤 실행하고, 바꾼 뒤에는 `docker compose up --detach`로 컨테이너에 반영합니다.

```bash
docker compose exec backend python manage.py seed_demo
```

| 계정 | 조직 | 역할 | 비밀번호 |
| --- | --- | --- | --- |
| `admin-all` | 새봄유통 | ADMIN(조직 전체 관리) | `DEMO_PASSWORD` |
| `admin-purchasing` | 새봄유통 | ADMIN(구매팀 관리) | `DEMO_PASSWORD` |
| `member-purchasing` | 새봄유통 구매팀 | MEMBER | `DEMO_PASSWORD` |
| `demo-purchasing`, `demo-sales`, `demo-hanbit` | 새봄유통 구매팀, 새봄유통 영업팀, 한빛유통 | DEMO | 없음(시연 로그인으로만 입장) |

멤버십은 API가 아니라 명령으로 바꿉니다. 철회는 행을 지우지 않고 `revoked_at`을 채우며, 로그인해 있던 사용자도 바로 다음 요청부터 접근을 잃습니다.

```bash
docker compose exec backend python manage.py revoke_membership --org <조직 UUID> --user <username>
docker compose exec backend python manage.py grant_membership --org <조직 UUID> --user <username> --role MEMBER --department 구매팀
```

멈추려면 `docker compose down`, 데이터베이스 볼륨까지 지우려면 `docker compose down --volumes`입니다.

### 문서·업로드 API

조직 업무 경로 `/api/v1/organizations/{org_id}/` 아래입니다. 모두 `ADMIN`만 쓰고(`MEMBER`·`DEMO`의 읽기 전용 목록은 열람 ACL이 생기는 이슈 7에서 추가됩니다) 쓰기는 `Idempotency-Key`(UUIDv4)가 필수입니다. 문서는 `AdminScope` 안에서만 보입니다(`ORG_ALL`은 조직 전체, `DEPARTMENT`는 자기 부서에만 열람이 제한된 문서). 저장 전·파일 대기 문서의 이름은 만든 사람과 `ORG_ALL`만 봅니다. 그 밖은 없는 문서와 같은 404입니다.

| 경로 | 내용 |
| --- | --- |
| `POST upload-batches/` | `target_folder_id`, `scope`(필수), `items[]`(`relative_path`, `size`). 한 트랜잭션으로 상한 검사, 폴더 만들기(위에서 아래, 이미 있는 이름은 합침), 파일마다 `UPLOAD_PENDING` 문서를 만들고 201. 확장자가 맞지 않거나 형식별 상한을 넘은 파일은 `skipped[]`. 묶음 상한(50개, 200 MiB, `config/limits.py`)을 넘으면 413 `LIMIT_EXCEEDED`(`limit_kind`) |
| `POST documents/{id}/file/` | `multipart/form-data` `file`. 확장자+매직 바이트, 형식별 크기, 암호 PDF를 동기 검증하고 원본을 내용 주소로 저장한 뒤 버전(`VALIDATED`)과 작업(`QUEUED`, `INITIAL`)을 만들고 202. 파일 대기 문서만 되고 다른 상태는 409 `DOCUMENT_STATE_CONFLICT`. 같은 키 재전송은 202를 재생하고 작업이 늘지 않습니다 |
| `GET upload-batches/{id}/`, `POST upload-batches/{id}/cancel/` | 요약(폴더별 완료·진행·실패, 파일별 단계, `skipped[]`)과 취소. 만든 사람과 `ORG_ALL`만이고 그 밖은 404. 취소는 묶음 -> 문서(id 순) 잠금 뒤 대기 문서만 물리 삭제하고(도착과 겹치면 `READY` 보존) 그 문서를 대상으로 가진 멱등 기록을 지웁니다 |
| `GET documents/`, `GET documents/{id}/` | `updated_at DESC, id DESC`, 선택 `folder_id`·`format`·`job_status` |
| `PATCH documents/{id}/`, `DELETE documents/{id}/` | `title`·`folder_id`만(열람 범위는 바뀌지 않음), 소프트 삭제 |
| `POST documents/{id}/versions/`, `POST documents/{id}/reindex/` | 새 버전은 문서와 같은 형식만(다르면 422 `FORMAT_MISMATCH`), 작업 `REPLACE`·`REINDEX` 접수 |
| `GET documents/{id}/jobs/`, `GET jobs/{id}/`, `GET jobs/?idempotency_key=`, `POST jobs/{id}/retry/` | 작업 조회와 재시도(현재 목표의 실패만, 입력 자체 실패는 409 `JOB_NOT_RETRYABLE`) |

색인 워커(작업 가져오기·임대·활성 전환)는 이슈 6입니다. 이 이슈는 `QUEUED` 작업 행을 만듭니다. 업로드 원본은 로컬 볼륨의 내용 주소 파일(`org/{org_id}/sha256/{sha256}`)이고 경로는 `KH_ORIGINAL_STORAGE_ROOT`(기본 `/data/originals`, compose `originals-data` 볼륨)입니다.

### 형식 API와 형식 모듈

`GET /api/v1/organizations/{org_id}/formats/`는 이 배포에 켜진 형식 표를 줍니다. 조직 구성원이면 역할과 상관없이 읽고(`ADMIN`·`MEMBER`·`DEMO`), 응답은 목록 규약(`count`, `next`, `previous`, `results`)입니다. 한 항목은 `format`, `label`, `extensions`, `magic_summary`, `locator_kind`, `viewer`, `edit_grade`, `max_bytes`(업로드 상한), `icon_key`(Lucide 이름)입니다. 켜는 형식은 `KH_ENABLED_FORMATS`(쉼표 구분, 대소문자 무시, 기본 `pdf,md,txt`)로 정합니다. 모르는 이름이 있으면 시작할 때 설정 읽기가 실패하고(요청마다 검증하지 않습니다) 시스템 검사 `library.E001`이 설정 값을 다시 봅니다. `edit_grade` 값 이름(`UPLOAD_ONLY`, `SOURCE_TEXT`, `RICH_TEXT`, `TABLE_VALUES`, `SLIDE_FORM`)은 잠정입니다.

`backend/library/formats/`는 DB 모델이 없는 순수 라이브러리입니다.

| 파일 | 내용 |
| --- | --- |
| `registry.py` | 8형식 표(확장자, 위치 종류, 뷰어, 아이콘, 청킹 범위, 매직 바이트). 켜진 형식만 `enabled_formats()`로 나옵니다 |
| `locator.py` | 위치 종류 5개(`page`, `heading`, `sheet_range`, `slide`, `line`)와 검증기, `data-loc` 앵커 직렬화, `ChunkBlock` CHECK에 쓸 SQL 조각(`LOCATOR_KIND_CHECK_SQL`, `check_sql()`). 위치 종류를 정의하는 곳은 여기 한 곳입니다 |
| `pdf.py`, `md.py`, `txt.py` | `parse(path)`(정규 블록 + 위치), `to_html(blocks)`(`data-loc` 앵커). PDF는 쪽 수가 `PDF_MAX_PAGES`를 넘으면 한 쪽도 읽기 전에 `PDF_PAGE_LIMIT`(작업 실패)로 끝나고, 다단 쪽은 단마다 문단을 묶어 왼쪽 단부터 읽습니다 |
| `sanitize.py` | nh3 허용 목록(제목, 문단, 목록, 표, 강조, 코드, 줄바꿈, `http`·`https`·`mailto` 링크, `data-loc`). 스크립트, 이벤트 속성, `style`, iframe, 폼, 이미지는 뺍니다 |
| `errors.py`, `names.py` | 작업 실패 예외(`PDF_PAGE_LIMIT`, `LOCATOR_MISMATCH`)와 형식 이름·`KH_ENABLED_FORMATS` 읽기 |
| `consistency.py` | `check_locators_match()`: 블록 locator 집합 = HTML `data-loc` 집합. 어긋나면 `LocatorMismatch`(작업 실패 코드 `LOCATOR_MISMATCH`) |
| `chunking.py` | PDF는 한 쪽 안 연속 문단, 나머지는 문서 안 연속 블록. `ordinal`은 0부터, 청크 위치는 첫 블록의 locator |
| `sniff.py` | 확장자 + 매직 바이트 검사(PDF 시그니처는 앞 1024바이트 안 어디든 됩니다). 어긋나면 415 `FILE_UNSUPPORTED_TYPE`(PDF 확장자는 `PDF_UNSUPPORTED_TYPE`) |
| `pipeline.py` | `process(format, path)`: parse, to_html, 정화, 정합 검사, 청킹 한 줄(색인 워커가 쓸 자리) |

PDF 파서는 처리한 쪽의 캐시를 비우고 쪽 객체를 버립니다(`flush_cache()`, `pdf.pages[i] = None`, 0단계 측정 기록 2절). 메모리 수치는 `library/formats/pdf.py`, `tests/test_formats_pdf_memory.py`와 같은 표기입니다. 0단계 측정 기록(extract_text_lines, 300쪽)은 쪽 객체 버림 80 MiB, `flush_cache()`만 857 MiB, 정리 없음 1,365 MiB이고, 이 구현(extract_words)을 이슈 4가 합성 100쪽의 VmHWM으로 다시 잰 값은 버림 51.2 MiB, `flush_cache()`만 51.2 MiB, 정리 없음 449.1 MiB입니다. `tests/test_formats_pdf_memory.py`가 150 MiB 상한으로 정리 없음을 막고, 쪽 객체 버림만 빠지는 회귀는 쪽 객체 생존 시험(`test_formats_pdf.py`)이 막습니다. 시험용 합성 PDF는 `tests/format_samples.py`가 만들고(ReportLab 내장 CJK 글꼴, 가상 회사 새봄유통), 큰 파일은 저장소에 넣지 않습니다. 청크 글자 수 상한 `CHUNK_MAX_CHARS`(800)는 잠정 값이고 이슈 18에서 정합니다.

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
backend/    Django 프로젝트(config: 문제 응답, 예외 처리, 페이지네이션)와 앱 7개
            organizations, library, search, answers, conversations, evaluation, idempotency
            library 안 패키지: folders(폴더 모델·서비스·API), formats(형식 레지스트리·위치·형식 모듈·`GET formats/`), documents(문서·버전·작업·청크 모델, 접수, 원본 저장소), upload_batch(묶음 모델·등록·요약·취소). 자리만 있는 패키지: viewer, converters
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
