# KnowledgeHub AI

사내 가상 문서(구매 규정, 업무 매뉴얼)에 한국어로 질문하면, 질문한 사람이 열람할 수 있는 문서의 근거 위치(쪽, 절, 표 행, 슬라이드)만 인용해 답변하는 서비스입니다. FullStack 포트폴리오의 두 번째 서비스이며, 데이터는 모두 가상입니다.

- 백엔드: Django 5.2, Django REST Framework, PostgreSQL 17(pgvector, pg_bigm, ltree)
- 프런트엔드: Next.js, TypeScript, Tailwind CSS, shadcn/ui, Lucide
- 실행: Docker Compose

구현은 GitHub 이슈 순서로 진행합니다. 지금은 편집 서비스(이슈 10)까지 구현했습니다. 화면은 첫 화면 한 장이고, API는 상태 확인(`/api/v1/health/`), 인증(`/api/v1/auth/`), 폴더·형식·문서·업로드·작업(`/api/v1/organizations/{org_id}/`)입니다.

## 로컬에서 실행하기

필요한 것은 Docker(Compose v2)와 Git입니다. Python과 Node.js는 컨테이너 안에서 돌아서 따로 설치하지 않아도 됩니다.

```bash
git clone https://github.com/SeungH99/KnowledgeHub.git
cd KnowledgeHub
cp .env.example .env
docker compose up --build --detach --wait --wait-timeout 300
```

처음에는 PG 이미지를 빌드하면서 pg_bigm을 소스에서 컴파일하므로 몇 분 걸립니다. `--wait`가 끝나면 서비스(db, backend, 색인 워커 worker, frontend)가 모두 준비된 것입니다. 데이터베이스가 뜬 뒤 `migrate` 서비스가 마이그레이션을 적용하고(확장 3개 `vector`, `pg_bigm`, `ltree`를 `CREATE EXTENSION`으로 켭니다), 그다음에 백엔드와 프런트엔드가 시작합니다.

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
| `GET /api/v1/auth/session/` | 로그인한 사용자와 유효한 소속 조직·역할(철회된 소속은 빠집니다). 조직마다 `admin_scope`(ADMIN만 `ORG_ALL`·`DEPARTMENT`·`null`)를 더해 화면이 서버가 거절할 폴더 동작을 보이지 않게 합니다 |
| `POST /api/v1/auth/logout/` | 204. 서버 세션 삭제 |
| `POST /api/v1/auth/demo-login/` | 체험 계정 로그인. `KH_DEMO_LOGIN_ENABLED=1`인 배포에서만 있고 꺼져 있으면 404입니다. 기본은 꺼짐. 비밀번호가 없는(`set_unusable_password`) 체험 계정만 들어옵니다 |

오류는 RFC 9457 `application/problem+json`이고 모든 응답에 `X-Request-ID`가 있습니다. 로그인과 시연 로그인은 IP당 요청 제한이 있고(기본 분당 10회, `KH_LOGIN_RATE`·`KH_DEMO_LOGIN_RATE`), 넘으면 429 `RATE_LIMITED`와 `Retry-After` 헤더로 답합니다. 앞단 프록시 뒤에서는 `KH_NUM_PROXIES`를 프록시 수로 맞춥니다(기본 0은 `X-Forwarded-For`를 믿지 않습니다). 조직 업무 API(`/api/v1/organizations/{org_id}/...`)는 다른 조직, 없는 조직, 철회된 멤버십을 모두 같은 404로 답하고, 같은 조직에서 역할이 모자라면 403 `ROLE_REQUIRED`입니다.

### 폴더 API

조직 업무 경로 `/api/v1/organizations/{org_id}/folders/` 아래입니다. 읽기(`GET folders/`)는 모든 역할이 쓰고(`ADMIN`은 모든 폴더, `MEMBER`·`DEMO`는 열람할 수 있는 문서가 하위에 있는 폴더만, 항목은 `id`, `parent_id`, `name`, `has_children`뿐) 쓰기는 `ADMIN`만이며 `Idempotency-Key`(UUIDv4) 헤더가 필수입니다.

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

조직 업무 경로 `/api/v1/organizations/{org_id}/` 아래입니다. 쓰기와 상세는 `ADMIN`만 쓰고(목록 `GET documents/`는 모든 역할이 읽습니다) 쓰기는 `Idempotency-Key`(UUIDv4)가 필수입니다. 문서는 `AdminScope` 안에서만 보입니다(`ORG_ALL`은 조직 전체, `DEPARTMENT`는 자기 부서에만 열람이 제한된 문서). 저장 전·파일 대기 문서의 이름은 만든 사람과 `ORG_ALL`만 봅니다. 그 밖은 없는 문서와 같은 404입니다.

| 경로 | 내용 |
| --- | --- |
| `POST upload-batches/` | `target_folder_id`, `scope`(필수), `items[]`(`relative_path`, `size`). 한 트랜잭션으로 상한 검사, 폴더 만들기(위에서 아래, 이미 있는 이름은 합침), 파일마다 `UPLOAD_PENDING` 문서를 만들고 201. 확장자가 맞지 않거나 형식별 상한을 넘은 파일은 `skipped[]`. 묶음 상한(50개, 200 MiB, `config/limits.py`)을 넘으면 413 `LIMIT_EXCEEDED`(`limit_kind`) |
| `POST documents/{id}/file/` | `multipart/form-data` `file`. 확장자+매직 바이트, 형식별 크기, 암호 PDF를 동기 검증하고 원본을 내용 주소로 저장한 뒤 버전(`VALIDATED`)과 작업(`QUEUED`, `INITIAL`)을 만들고 202. 파일 대기 문서만 되고 다른 상태는 409 `DOCUMENT_STATE_CONFLICT`. 같은 키 재전송은 202를 재생하고 작업이 늘지 않습니다 |
| `GET upload-batches/{id}/`, `POST upload-batches/{id}/cancel/` | 요약(폴더별 완료·진행·실패, 파일별 단계, `skipped[]`)과 취소. 만든 사람과 `ORG_ALL`만이고 그 밖은 404. 취소는 묶음 -> 문서(id 순) 잠금 뒤 대기 문서만 물리 삭제하고(도착과 겹치면 `READY` 보존) 그 문서를 대상으로 가진 멱등 기록을 지웁니다 |
| `GET documents/`, `GET documents/{id}/` | `updated_at DESC, id DESC`, 선택 `folder_id`·`format`·`job_status`(`ADMIN`만, 관리 범위 안 문서에만 걸림). 목록은 `ADMIN`이 관리 범위 안 문서(상세와 같은 모양 + `can_manage: true`)와 열람할 수 있는 `READY` 문서의 합집합(관리 범위 밖 문서는 `MEMBER`와 같은 5개 필드 + `can_manage: false`뿐이고 상세는 404), `MEMBER`·`DEMO`가 열람할 수 있는 `READY` 문서만(`id`, `title`, `format`, `folder_id`, `updated_at`). 상세는 `ADMIN`만 |
| `PATCH documents/{id}/`, `DELETE documents/{id}/` | `title`·`folder_id`만(열람 범위는 바뀌지 않음), 소프트 삭제 |
| `POST documents/{id}/versions/`, `POST documents/{id}/reindex/` | 새 버전은 문서와 같은 형식만(다르면 422 `FORMAT_MISMATCH`), 작업 `REPLACE`·`REINDEX` 접수 |
| `GET documents/{id}/jobs/`, `GET jobs/{id}/`, `GET jobs/?idempotency_key=`, `POST jobs/{id}/retry/` | 작업 조회와 재시도(현재 목표의 실패만, 입력 자체 실패는 409 `JOB_NOT_RETRYABLE`) |

접수는 `QUEUED` 작업 행을 만들고, 색인 워커(아래 "색인 워커와 임베딩")가 그 행을 가져가 처리합니다. 업로드 원본은 로컬 볼륨의 내용 주소 파일(`org/{org_id}/sha256/{sha256}`)이고 경로는 `KH_ORIGINAL_STORAGE_ROOT`(기본 `/data/originals`, compose `originals-data` 볼륨)입니다.

### 색인 워커와 임베딩

`worker` 서비스(백엔드와 같은 이미지, `python manage.py run_index_worker`, 원본 볼륨 공유, `mem_limit` 없음)가 `QUEUED` 작업을 가져와 문서를 검색 가능한 색인으로 만듭니다. 작업 큐는 `IndexJob` 행이고 Celery와 Redis는 없습니다. `--once`는 큐가 빌 때까지 처리하고 끝납니다(시험·스모크용).

```text
가져오기(트랜잭션 하나): QUEUED 또는 임대 만료 RUNNING 한 행을 FOR UPDATE SKIP LOCKED로 잡는다(오래된 순).
  WHERE NOT EXISTS가 사용자별 상한(2)이 찬 사용자를 뺀다. attempt가 최대 시도에 닿은 행은 FAILED(WORKER_LOST)로 닫는다.
  사용자별 pg_try_advisory_xact_lock(hashtext(user_id))를 못 잡으면 건너뛰고, 잡은 뒤 실행 수를 다시 센다.
처리: 원본 -> 파싱 자식 프로세스(RLIMIT_AS 512 MiB를 파서 import 전에, 벽시계 60초) -> parse() -> to_html() -> nh3 -> 위치 정합(LOCATOR_MISMATCH)
  -> 버전별 정화 HTML 저장(PDF 제외) -> 임베딩 -> 청크·블록·벡터 쓰기. 처리 중 임대를 주기적으로 연장한다.
활성 전환(Document -> IndexJob 잠금): 삭제 안 됨(DOCUMENT_DELETED), 목표 일치(STALE_TARGET), 임대 토큰 일치(LEASE_LOST, 조용히 멈춤)를 확인한 뒤
  이전 활성 버전 SUPERSEDED, 이 버전 ACTIVE, 활성 포인터 쌍 교체, 작업 READY. 걸리면 작업만 FAILED이고 활성 포인터는 그대로다.
```

종료 신호(SIGTERM·SIGINT)를 받으면 처리 중인 작업의 파싱 자식을 죽이고 임대를 반납해 작업을 `QUEUED`로 되돌립니다(시도 횟수는 쓰지 않습니다). 파싱 자식은 새 세션에서 돌아 터미널의 Ctrl-C가 자식에게 닿지 않고, 부모가 사라지면 자식은 스스로 죽습니다(벽시계 + 10초). 한 파일이 한도를 넘으면 그 작업만 `FAILED`(`PARSE_RESOURCE_LIMIT`, `PARSE_TIMEOUT`, `PDF_PAGE_LIMIT` 등)이고 워커는 다음 작업으로 갑니다. 파싱 실패는 예외 종류로 가르지 않습니다: 설계된 실패(`JobFailure`)는 그 코드 그대로, 그 밖의 모든 예외와 보고 없는 비정상 종료는 한 갈래(메모리 한도 초과로 보이면 `PARSE_RESOURCE_LIMIT`, 아니면 PDF는 `PDF_CORRUPTED`, 다른 형식은 `INTERNAL_ERROR`)입니다. 자식은 `/proc/self/status`의 `VmHWM`을 직접 보고하고, 환경에 DB 비밀번호·장고 비밀 키·임베딩 키를 받지 않습니다.

**임베딩**(OPEN-02, 사용자 결정 2026-12-10): Voyage AI `voyage-4`, 1024차원(`ChunkEmbedding.embedding`은 `vector(1024)`, 인덱스 없음). 색인은 `input_type="document"`, 질의는 `"query"`입니다. 클라이언트는 표준 라이브러리 HTTP로 `https://ai.mongodb.com/v1/embeddings`(Atlas 모델 API 키, 지역 범위 키는 `KH_EMBEDDING_ENDPOINT`)를 부르고, 429·5xx·연결 오류(`http.client` 예외 포함)만 한 번 다시 보냅니다. 요청 한 번에는 전체 마감 20초가 있고(소켓 동작마다가 아닙니다. 응답을 흘려 보내도 마감 뒤 `EMBEDDING_FAILED`) 기다리는 동안 임대를 계속 늘립니다. 글 하나는 임베딩 입력만 8,000자에서 자르고(청크 원문과 키워드 검색은 그대로) 요청 하나는 글 128개·200,000자 이하입니다. 근거는 voyage-4 글 하나 문맥 32,000 토큰(https://platform.claude.com/docs/en/build-with-claude/embeddings)과 요청 하나 글 1,000개·320K 토큰(https://docs.voyageai.com/reference/embeddings-api)이고 한 글자를 한 토큰으로 쳐도 넘지 않는 값입니다. 공급자 오류는 작업 `FAILED`(`EMBEDDING_FAILED`, `next_action: RETRY`)이고 `POST jobs/{id}/retry/`로 다시 시도합니다. 시험·CI·로컬 기본은 결정적 가짜 클라이언트(`fake-hash-1024`, 낱말 해시 특징이라 같은 글은 같은 벡터)이고 네트워크를 쓰지 않습니다.

| 환경 변수 | 내용 |
| --- | --- |
| `KH_EMBEDDING_BACKEND` | `fake`, `voyage` 또는 `recorded`(저장소의 녹화 벡터 재생, 이슈 18). 비워 두면 `VOYAGE_API_KEY`가 있을 때만 `voyage`, 없으면 `fake` |
| `KH_EMBEDDING_RECORDED_FILE` | `recorded` 백엔드가 읽는 녹화 벡터 파일(기본 `backend/evaluation/recorded/embeddings.jsonl.gz`). 파일이 없거나 입력이 빠져 있으면 가짜로 물러서지 않고 실패합니다 |
| `VOYAGE_API_KEY` | Atlas Voyage 모델 API 키. `.env`에만 두고 커밋하지 않습니다 |
| `KH_EMBEDDING_ENDPOINT` | 기본 `https://ai.mongodb.com/v1/embeddings` |

**임대·폴링·시도 값(OPEN-12, 잠정)**: `backend/config/limits.py`.

| 값 | 설정 | 근거 |
| --- | --- | --- |
| 임대 길이 | `INDEX_LEASE_SECONDS = 120` | 파싱 벽시계(60초)와 임베딩 요청 최악(약 50초) 뒤에도 남는다. 값 사이 관계는 `tests/test_index_limits.py`가 지킵니다 |
| 연장 주기 | `INDEX_LEASE_RENEW_SECONDS = 30` | 파싱 대기 중 0.25초마다, 임베딩 배치 사이마다 `beat()`를 부르고 30초가 지났을 때만 DB를 갱신한다. 임대 길이의 1/4 |
| 폴링 주기 | `INDEX_POLL_SECONDS = 2` | 가져오기 한 번이 9 ms(200개 백로그, 사용자 상한 찬 경우 포함)라 2초 폴링의 DB 부담은 무시할 만하다 |
| 최대 시도 | `INDEX_MAX_ATTEMPTS = 3` | 워커가 죽는 입력을 3번까지 다시 가져가고 그 뒤 `WORKER_LOST`로 닫는다 |
| 사용자별 동시 작업 | `INDEX_JOBS_PER_USER_CONCURRENT = 2` | OPEN-23 잠정값. 임대가 만료된 작업은 세지 않는다 |

측정(2026-12-10, 로컬 Docker(24 vCPU, 다른 컨테이너와 CPU 공유), 가상 문서, 값은 `docker compose exec backend python manage.py shell`로 잰 것이고 **t3.medium에서는 재지 않았다(OPEN-24)**): 파싱 자식 프로세스 시작(Django import) 약 0.95초. 파싱 시간·`VmHWM`: md 2 KiB 0.95초·57 MiB, md 2 MiB(블록 5,965개) 1.5초·88 MiB, txt 2 MiB 1.1초·72 MiB, PDF 10쪽 1.7초·77 MiB, PDF 100쪽 8.4초·83 MiB(`VmPeak` 113 MiB, 한도 512 MiB). 작업 하나(파싱, 가짜 임베딩, 청크 쓰기, 활성 전환) md 2 KiB 1.1초, md 2 MiB(청크 1,394개) 3.2초, PDF 100쪽 8.7초. 가져오기 9 ms, 임대 연장 1 ms. 한도 값(벽시계 60초, 512 MiB)에 7배 이상의 여유가 있어 임대 120초가 파싱 벽시계보다 길고, 처리 중 연장은 느린 임베딩 공급자 응답을 위한 것이다. 실제 임베딩 지연과 t3.medium 시간이 나오면 값을 다시 정한다.

### 검색과 열람 API

**열람 ACL은 한 곳**(`backend/search/acl.py`)에만 있습니다. 조건 6개(활성 멤버십, 같은 조직·지우지 않음, `READY`와 활성 색인, 조직 공개 또는 지정 부서 소속, 청크가 활성 색인·활성 버전에 속함, 선택적 폴더 범위 `path <@`)의 SQL 조각을 `search/api.py`의 공개 함수가 부분 질의로 씁니다: `allowed_documents(scope, ids=None)`, `allowed_chunks(scope, ids)`, `visible_folders(scope)`(모두 QuerySet), `candidates(scope, query)`(키워드 + 벡터 + RRF), `explain_access(scope, document_id)`(행을 하나씩 읽는 쌍별 설명 함수, 집합 SQL과 의도적으로 따로 구현). `scope`는 `AccessScope(org_id, user_id, folder_id=None)`입니다. 트리, 목록, 뷰어, 청크, 후보가 모두 이 조각을 지나고 `tests/test_search_single_acl_site.py`가 ACL 표지가 이 파일 밖에 나오면 실패합니다. 동치 시험(`tests/test_search_equivalence.py`)은 사용자 10명(관리자 2, 부서 없는 멤버, 구매팀·영업팀·양쪽 멤버, 체험 계정, 철회된 멤버, 멤버가 아닌 사용자, 다른 조직 멤버) x 문서 26개(상태 5종 x 열람 범위 5종 + 다른 조직 1개) 전 조합과 폴더 범위 조건에서 집합 SQL과 설명 함수의 허용·거절이 같은지, 폴더 가시성이 설명 함수로 계산한 기대와 같은지 확인합니다.

| 경로(`/api/v1/organizations/{org_id}/` 아래) | 내용 |
| --- | --- |
| `GET chunks/{id}/` | 모든 역할. 문서·버전·첫 블록 위치(`locator`, `location_label`)·`blocks[]`·`file_url`. 열람 ACL과 활성 색인 소속을 요청마다 판정 |
| `GET documents/{id}/versions/{vid}/file/` | 활성 버전 원본. PDF는 `Accept-Ranges: bytes`, 구간 하나는 206, 만족할 수 없으면 416(`Content-Range: bytes */크기`), 모양이 틀리거나 구간이 여럿이면 `Range`를 무시하고 200. 그 밖의 형식과 `?download=1`은 `attachment`. `Content-Type`은 문서 제목이 아니라 형식으로 정합니다. 조각마다 판정 |
| `GET documents/{id}/view/` | 열람 전용 문서 화면: `viewer`(`pdfjs`, `html`, `table_html`), `content_url`, 선택 `?version_id=`가 활성이 아니면 현재 버전을 열고 `notice`(`cited_version_no`, `current_version_no`, `message`) |
| `GET documents/{id}/view/content/` | 저장된 정화 HTML(`text/html`), `Content-Security-Policy: sandbox; default-src 'none'`와 `X-Frame-Options: DENY`(화면은 fetch로 읽어 iframe `srcdoc`에 넣습니다). PDF에는 없다(404) |
| `GET access-check/users/`, `access-check/documents/`, `access-check/?user_id=&document_id=` | 접근 판정 확인. `ADMIN`만(`MEMBER`·`DEMO`는 403). 사용자는 현재 조직 유효 멤버, 문서는 이름이 보이는 관리 범위 안 문서. 범위 밖은 같은 404. 사유 4개(`MEMBERSHIP`, `DEPARTMENT`, `DELETED`, `ACTIVE_VERSION`) |

위 열람 응답은 모두 `Cache-Control: no-store, private`이고(거절 404와 401에도) 없는·권한 없는·지운·저장 전·파일 대기·활성 색인 없는 문서는 같은 404 본문입니다. 철회(멤버십·부서·열람 범위·삭제·재색인)는 커밋 직후 첫 요청부터 반영됩니다(결과 캐시가 없고 요청마다 판정).

**검색 후보**(`candidates`): 질의에서 글자·숫자 낱말을 뽑아 순한글 낱말은 조사·어미 접미사 하나를 뗀 어간으로 바꾸고 기능어로만 읽히는 질문 낱말(의문사, 하다·되다·있다·없다·이다 활용형)은 빼 앞 8개로(`search/words.py`, 형태소 분석기 없이 접미사 규칙과 불용어 목록, 어간이 2글자 미만이면 떼지 않고 영문 머리 + 조사 꼴("VPN을")은 조사만 떼고 그 밖의 영문·숫자·섞인 낱말은 그대로, 이슈 43) `lower(c.text) LIKE lower('%낱말%')`로 후보를 고르고(대소문자를 가리지 않습니다. `lower(text)`에 건 pg_bigm `gin_bigm_ops` GIN 색인 `chunk_text_bigm_idx`, 2음절도 색인을 씁니다) 질의 낱말을 많이 가진 순으로 순위를 매기며, 벡터는 현재 임베딩 모델의 벡터만 코사인 거리 정확 검색(색인 없음)입니다. 두 갈래 모두 ACL 조인을 순위 계산 전에 적용하고 RRF(k=60)로 합칩니다. 후보 수(30, 30)와 RRF 상수 60은 이슈 18 단계 B 실측 뒤 확정했고(2026-12-14), 결과 20과 `statement_timeout` 5초는 `config/limits.py`의 잠정값입니다. 질의 임베딩 실패와 DB 시간 초과는 503 `SEARCH_UNAVAILABLE`입니다. 근거 충분성 판정(`search/sufficiency.py`)은 허용된 이전 청크가 있으면 통과, 후보가 없으면 보류, 아니면 벡터 최고 유사도가 τ(`EVIDENCE_TAU` 0.42, 잠정) 이상일 때만 통과입니다. 키워드 적중은 순위에만 쓰고 판정에는 쓰지 않습니다(이슈 42). τ는 voyage-4 녹화 기준이라 가짜 임베더(시험, 가짜 백엔드 스택)에는 적용하지 않고 후보가 있으면 통과시킵니다. 시험과 CI는 가짜 임베딩만 씁니다.

**측정**(OPEN-03·04, 2026-12-10, 로컬 Docker(24 vCPU, 다른 컨테이너와 CPU 공유), 합성 가상 한글 코퍼스, `docker compose exec backend python manage.py measure_search --chunks N --queries Q`가 한 트랜잭션에서 만들고 되돌립니다. **t3.medium에서는 재지 않았고(OPEN-24) 임베딩 호출은 가짜라 네트워크 시간이 없습니다**). 문서의 70%는 조직 공개, 20%는 사용자의 부서, 10%는 다른 부서(ACL이 거름). 질의 8종(2음절 한 낱말부터 4낱말까지)을 돌려가며 `candidates()` 한 번(키워드 + 벡터 + RRF)의 벽시계를 쟀습니다.

| 청크 수 | p50 | p95 | max | 키워드 갈래 단독(`EXPLAIN ANALYZE`) | 벡터 갈래 단독(정확 검색) |
| --- | --- | --- | --- | --- | --- |
| 20,000 | 284 ms | 347 ms | 372 ms | 71 ms | 190 ms |
| 50,000 | 858 ms | 1,066 ms | 1,117 ms | 128 ms | 693 ms |
| 100,000 | 1,955 ms | 2,247 ms | 2,362 ms | 296 ms | 1,496 ms |

- **2음절 `lower(text) LIKE lower('%구매%')` 계획**(10만 청크, 22,478행이 걸리는 흔한 낱말): 기본 플래너가 `Bitmap Heap Scan on library_chunk` 아래 **`Bitmap Index Scan on chunk_text_bigm_idx`**(색인 1.4 ms, 전체 14.4 ms)를 고릅니다. 키워드 갈래 전체 계획(ACL 조인 포함)도 같은 색인을 씁니다. 색인이 `lower(text)` 표현식이라 대소문자를 가리지 않습니다.
- **측정의 흔들림**: 위 표는 PR 리뷰 반영(키워드 갈래 `lower()`) 뒤 다시 잰 값이고 같은 PC에서 다른 컨테이너가 시험을 돌리던 때라 흔들립니다. 벡터 SQL은 그대로인데 벡터 갈래만 잰 값이 리뷰 전 159, 487, 862 ms에서 190, 693, 1,496 ms로 늘었으므로 부하만으로 최대 70% 흔들립니다(리뷰 전 `candidates()` p95는 295, 851, 1,509 ms). 키워드 갈래는 `lower()`를 청크마다 계산해 리뷰 전 31, 64, 112 ms에서 71, 128, 296 ms로 늘었으며 부하를 빼도 약 2배(대소문자 무시의 값)로 봅니다.
- **p95 예산 800 ms**(OPEN-03): 합성 코퍼스에서 청크 2만 개(p95 347 ms)는 안, 5만 개(1,066 ms)는 밖이고 사이 어디서 넘는지는 이 측정만으로 정하지 못합니다(조용한 호스트의 리뷰 전 측정은 약 4만 5천 근처). 시간의 대부분은 벡터 정확 검색(청크마다 1024차원 거리 계산과 `chunkembedding` 조회)이고 합성 낱말 40개라 키워드 낱말마다 청크의 약 22%가 걸리는 최악에 가깝습니다. 실제 코퍼스는 낱말이 더 흩어져 키워드 갈래가 더 쌉니다.
- **OPEN-04 판정**: MVP 가상 코퍼스(수백~수천 청크)는 정확 검색으로 예산 안입니다. 청크가 2만~4만 개를 넘기기 전에 다시 재고 HNSW와 반복 스캔(pgvector 1.0 기본 켜짐)으로 갈지 정합니다(지금은 인덱스를 두지 않았습니다).

### 대화 API

`conversations` 앱이 대화(`Conversation`), 턴(`Turn`), 질문별 범위(`TurnScope`, 폴더 FK 없는 uuid)를 저장합니다. 저장·목록·다시 열기·삭제는 이 앱이 하고 답을 만드는 일은 `answers` 앱이 합니다(아래 "질의와 생성"). 턴 쓰기는 `conversations.services.append_turn(subject, conversation, result)` 한 곳이고 질문, 범위 폴더 ID, 답 블록, 인용 청크, 인용 표시 사본(형식별 `locator`와 `location_label`, 근거 문단)을 받아 씁니다. 질의 처리는 `start_turn`(진행 중 턴을 만든다)과 `settle_turn`(응답 커밋이 `done`·`failed`로 바꾼다)으로 같은 잠금 규칙(`Conversation` 행 FOR UPDATE)을 따릅니다.

| 경로(`/api/v1/organizations/{org_id}/` 아래) | 내용 |
| --- | --- |
| `GET conversations/` | 모든 역할. 커서 페이지(`cursor`, `page_size`), 응답 `results[]`(`id`, `title`, `updated_at`)와 `next`. 제목만 내고 인용 사본에서 나온 필드는 없다 |
| `GET conversations/{id}/` | 대화와 `turns[]`. 열 때마다 답마다 재판정(현재 열람 ACL + 활성 색인)하고 통과하지 못한 답은 `hidden: true`로 본문·인용·사본 없이 낸다. 질문별 범위는 지금 보이는 폴더의 현재 이름만 낸다(지운·숨은·다른 조직 폴더는 이름도 ID도 없다) |
| `DELETE conversations/{id}/` | 대화와 턴을 실제로 지운다(204). CSRF만 필요하고 멱등 키는 쓰지 않는다 |

조회는 주체 `(org, user, visit)` 범위 매니저(`Conversation.objects.for_subject`) 한 곳을 지나고 범위 없는 조회는 예외입니다. 남의 대화, 다른 조직의 대화, 다른 방문 세션의 대화, 없는 대화, 형식이 틀린 ID는 열기와 삭제 모두 같은 404이고, `DEMO`인데 세션에 유효한 방문 세션이 없으면 401입니다. 시연 로그인은 방문 세션을 첫 DEMO 조직에만 만들므로(`DemoVisit`은 조직 하나, 체험 계정 세 개는 각각 조직 하나에 속한다) DEMO 멤버십이 여러 조직인 계정은 첫 조직 밖에서 401입니다. 시드 계정은 모두 한 조직이라 해당하지 않는 알려진 한계입니다. 다시 열기는 턴 수와 상관없이 `allowed_chunks` 1회와 `visible_folders` 1회만 부릅니다(`tests/test_conversation_reopen.py`, `tests/test_conversation_reopen_api.py`가 호출 횟수와 질의 수를 단언). 시험: `tests/test_conversation_models.py`(복합 FK·연쇄 삭제), `test_conversation_subject.py`, `test_conversation_citations.py`(위치 종류 5개), `test_conversation_append_turn.py`, `test_conversation_reopen.py`, `test_conversation_api.py`(404 경로·401), `test_conversation_concurrency.py`(응답 커밋과 삭제 경합, 실제 DB 연결 여러 개).

### 질의와 생성

`answers` 앱이 질의를 받아 검색하고 Claude로 답을 만든 뒤 서버가 인용을 대조해 내보냅니다(이슈 9). 공급자는 `claude-sonnet-5-5`(공식 `anthropic` SDK 2.20.0)이고, 키가 없으면 결정적 가짜 공급자가 답합니다(키 없는 fixture 모드). 테스트와 CI는 네트워크를 쓰지 않습니다.

| 경로(`/api/v1/organizations/{org_id}/` 아래) | 내용 |
| --- | --- |
| `POST queries/` | `question`(1~500자) 또는 `seed_question_id`, 선택 `conversation_id`·`scope_folder_id`. 멱등 키 없음. 응답은 `text/event-stream`: 첫 이벤트 `turn`, `stage` 3종(근거 검색, 답변 작성, 인용 확인), 끝에 `result`(또는 `error`) 하나. 스트림 전 오류(401, 403, 400, 404, 429 `GENERATION_IN_PROGRESS`·`APP_RATE_LIMITED`)는 problem+json이고 거절된 요청은 대화도 턴도 만들지 않습니다 |
| `GET seed-questions/` | 모든 역할. 현재 조직의 시드 질문 `results[]`(`id`, `text`) |

| 환경 변수 | 내용 |
| --- | --- |
| `KH_GENERATION_BACKEND` | `fake` 또는 `anthropic`. 비워 두면 `ANTHROPIC_API_KEY`가 있을 때만 `anthropic`, 없으면 `fake`(CI와 로컬 기본). `anthropic`인데 키가 비면 질의는 `PROVIDER_NOT_CONFIGURED` 근거 전용으로 닫힙니다 |
| `ANTHROPIC_API_KEY` | Anthropic API 키. `.env`에만 두고 커밋하지 않습니다. compose가 백엔드·워커·마이그레이션 서비스에 그대로 넘깁니다 |
| `KH_GENERATION_ENABLED` | `0`이면 모든 질의가 근거 전용이고 Claude 송신이 0회입니다(공개 시연 스위치) |
| `KH_FAKE_GENERATION_DELAY_SECONDS` | 가짜 공급자가 호출마다 기다리는 초(기본 0). stage 이벤트가 하나씩 도착하는 것을 눈으로 보고 싶을 때 올립니다 |

처리 흐름(시스템 아키텍처 4절과 같은 순서): 요청 스레드가 대화를 확인하고 진행 중 표시(DB 행)를 삽입하면서 진행 중 턴을 만든 뒤(429 순서: 같은 사용자·방문의 진행 중 행이 먼저 `GENERATION_IN_PROGRESS`, 없을 때만 시연 IP당 1건·시연 전체 동시 상한이 `APP_RATE_LIMITED`) DB 연결을 반납하고 처리 스레드를 띄웁니다. 처리 스레드는 이전 턴(저장된 턴에서 최근 T개와 인용 청크)과 현재 질문으로 검색하고(키워드+벡터+RRF, ACL 먼저), 근거 충분성 -> 플래그·키·시연 세션 한도·일일 지출 예약 -> DB 연결 반납 -> Claude 호출 -> 정산(별도 트랜잭션) -> 인용 대조 -> 응답 커밋 순서로 갑니다. 응답 커밋은 `Conversation`만 잠그고 실제로 조립해 보낸 청크 `sent[]`와 근거를 재판정 쿼리 1회로 다시 판정해 하나라도 불허면 답 전체를 버립니다. 연결이 끊겨도 처리 스레드는 끝까지 실행하고, 끝나기 전에 진행 중 표시와 연결을 풀어 결과를 받자마자 다음 질문을 보내도 429가 나지 않습니다. 공급자 429·시간 초과·거절·잘림·빈 응답·4xx·5xx는 HTTP 오류가 아니라 `result`의 `evidence_only`(허용 근거만)이고, 근거가 없거나 검증된 인용이 0개면 중립 문구의 `withheld`입니다. 없는·숨은·다른 조직·빈 폴더를 범위로 지정한 질문은 같은 코드 경로를 지나 응답 바이트가 같습니다(시험이 UUID·시각을 뺀 바이트를 비교).

**잠정값**(모두 `backend/config/limits.py`. 생성 평가(KH-F08)와 부하 측정 전이라 사용자 확인 대상입니다)

| 값 | 설정 | 근거 |
| --- | --- | --- |
| 모델·사고·effort | `claude-sonnet-5-5`, `thinking: between_tools`, `effort: medium`, `max_tokens` 1,500 | 문서(2026-12-11): Sonnet 5.5는 `thinking: disabled`가 400이고 `between_tools`가 가장 낮은 설정이며 effort high 이하에서만 받습니다. effort는 OPEN-14에 따라 생성 평가에서 low·medium·between_tools를 비교해 고정합니다 |
| SDK 시간·재시도 | `timeout` 45초, `max_retries` 1, `retry-after` 상한 10초 | SDK 기본(10분, 2회)을 쓰지 않습니다. SDK 2.20.0은 응답의 `retry-after`만큼 기다리고 상한이 플랫폼 한도인 약 49.7일뿐이라서(코드 확인, 시험 `test_a_huge_retry_after_is_cut_to_the_cap...`) 응답 훅으로 줄입니다. 호출 최악 벽시계 = 2 x 45 + 10 = 100초 |
| 처리 마감·gunicorn | 처리 마감 170초(임베딩 50 + 검색 5 + 호출 100 + 여유 15), gunicorn gthread `--threads 8 --timeout 240 --graceful-timeout 240`, 프로세스당 처리 스레드 4개 | 값 사이의 관계는 `tests/test_query_limits.py`(Dockerfile CMD 포함)가 지킵니다. 부하 측정은 아직 없습니다(OPEN-05·24) |
| 이전 턴·청크 | T 2, P 4, 새 후보 N 8, 근거 전용의 근거 최대 5개, 질문 500자 | T·P는 확정(2026-12-14, 이슈 49): 후속 질문 재측정(후속 20건, 이름표 반영 뒤) 기계 대용 정확도 T1 0.70, T2 0.75, T3 0.65, T4 0.75, T5 0.65(한 건이 5점이라 추세 없음), 입력 토큰 p50 T1 6,129, T2 6,459, T3 6,907. P 4 = 2턴 x 2청크(평가의 이전 턴이 청크를 하나씩만 인용해 P 2는 여러 청크 인용 턴으로 재지 못했다). N 8과 나머지는 잠정입니다 |
| 지출 | 일일 상한 $1.30(1,300,000 마이크로 달러), 단가 입력 $2·출력 $10·캐시 읽기 $0.10·캐시 쓰기 $2.50 per MTok, 글자당 토큰 상한 2 | 예산 약 $100에서 개발·평가·임베딩 몫을 뺀 공개 기간 몫을 가정한 값입니다. 단가는 문서(2026-12-11)와 같습니다 |
| 정산 규칙 | `usage`가 있으면 그 값. 없으면 호출의 모든 시도가 공급자의 깨끗한 거절(429와 408·409를 뺀 4xx)이면 0, 시간 초과·연결 실패·5xx·408·409가 한 번이라도 있으면 예약액 전부 | 재시도(`max_retries` 1)의 앞 시도가 이미 과금됐을 수 있어서 보수적으로 잡습니다(`ProviderResponse.possibly_billed`, 시험 `test_a_failure_without_usage_is_possibly_billed...`) |
| 시연 | 방문 세션당 생성 7회, 시연 전체 동시 3건, IP당 1건 | D8·D13의 N 값(측정 뒤) |

**공식 문서 확인(2026-12-11, `claude-api` 스킬과 Claude 플랫폼 문서 도구)**: [Search results](https://platform.claude.com/docs/en/build-with-claude/search-results)(`search_result` 블록 모양, 인용 필드 `search_result_index`·`start_block_index`·`end_block_index`(끝 미포함), citations는 요청 안에서 모두 켜거나 모두 끔, `search_result`는 user 메시지에만), [Handling stop reasons](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons)(`end_turn`, `max_tokens`, `refusal`·`stop_details`, `model_context_window_exceeded`), [API errors](https://platform.claude.com/docs/en/api/errors)(상태·SDK 예외 표, 429 `RateLimitError`, 504 `GatewayTimeoutError`, 클라이언트 시간 초과 `APITimeoutError`, 4xx `APIStatusError`, 재시도와 `retry-after`), [Claude Sonnet 5.5 migration guide](https://platform.claude.com/docs/en/models/sonnet-5-5/migration-guide)(400이 되는 인자 5개, `between_tools`, 가격, 강제 `tool_choice` 금지), [Claude Sonnet 5.5 overview](https://platform.claude.com/docs/en/models/sonnet-5-5/overview)(모델 ID, 가격 $2/$10, 캐시 읽기 $0.10), 스킬의 `python/claude-api/README.md`(timeout·max_retries·오류 처리·`usage` 필드). 토큰 사용량 필드는 `usage.input_tokens`, `output_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`입니다.

**키 없는 fixture 모드와 스모크**: 키가 없으면 가짜 공급자가 질문과 낱말을 가장 많이 공유하는 문단을 그대로 인용한 답을 냅니다(같은 입력이면 같은 답). 실행 중인 스택에서(PowerShell과 POSIX 공통, 컨테이너 안 `DEMO_PASSWORD`로 로그인):

```bash
docker compose exec -T -e DJANGO_DEBUG=1 backend python manage.py seed_demo          # 가상 조직·계정(이미 있으면 그대로)
docker compose exec -T backend python manage.py seed_questions                        # 가상 시드 질문
docker compose exec -T backend python manage.py smoke_query                           # 문서 하나를 올려 색인되면 질문하고 SSE를 result까지 읽는다
```

`smoke_query`는 기대한 `status`(기본 `answered`)와 인용 위치가 없으면 0이 아닌 코드로 끝납니다. 올린 스모크 문서는 ORG 공개라 방문자에게 보이고 검색을 오염시키므로 실행 전에 앞선 중단된 실행의 스모크 문서를 지우고, 끝나면(실패해도) 지웁니다(소프트 삭제). 이미 있는 코퍼스에 묻기만 하려면 `--skip-upload`(아무것도 올리거나 지우지 않음)입니다. 공급자 4xx 설정 오류는 `evidence_only`로 떨어져 여기서 잡힙니다. 서버 배포의 스모크는 이 명령이 아니라 `deploy/smoke.sh`입니다(아키텍처 8.1, 시드 질문을 차례로 물음). 정리 명령은 `manage.py cleanup_daily`입니다(아래 "매일 정리", 질의 몫인 만료된 진행 중 표시와 고아 지출 예약은 그 첫째·넷째 단계). 실제 키로 평가할 때는 `.env`에 `ANTHROPIC_API_KEY`를 넣고 `KH_GENERATION_BACKEND`를 비워 둡니다(이 이슈에서는 실제 API를 한 번도 부르지 않았습니다).

시험(이 이슈에서 282개 더함, 모두 네트워크 없음): `tests/test_generation_fake.py`·`test_generation_anthropic.py`(httpx2 MockTransport로 SDK 전체 경로: 요청 모양, 429·시간 초과·4xx·5xx 분류, `stop_reason`, 인용 해석, `retry-after` 상한, 로그에 질문 없음)·`test_generation_backend.py`, `test_answers_models.py`(복합 FK, 부분 유일 제약), `test_answers_verify.py`(인용 대조), `test_answers_spend.py`(예약, 정산, 회수, 상한 동시성, 정산과 회수의 경합), `test_answers_inprogress.py`(429 순서, advisory lock 동시성), `test_answers_pipeline.py`·`test_answers_pipeline_followup.py`(결과 상태 표, 후속 질문, 철회된 저장 청크 응답 동일성, 응답 커밋 재판정, 폴더 범위 응답 동일), `test_query_api.py`(SSE 이벤트 순서, 스트림 전 problem+json, 끊김, 생성 중 삭제·철회, 상한 뒤 송신 0회, DB 연결 수 불변, 폴더 범위 응답 바이트 동일, 시연 방문), `test_query_stream.py`, `test_query_limits.py`(값 사이 관계, Dockerfile CMD), `test_smoke_query.py`(실제 HTTP 서버에 대한 스모크 명령), `test_conversation_turn_lifecycle.py`. 동시성·경합 시험은 코드를 잠시 망가뜨려(`DailySpend` 잠금 제거, 정산의 이중 해제, 시연 advisory lock 제거, 큐 상한, `retry-after` 훅 제거, 연결 반납 제거, 재판정 폐기 제거) 실패하는 것을 확인했습니다.

### 편집 서비스

`backend/library/editing`이 편집 임대, 임시 저장, 저장, 충돌 사본을 맡습니다(이슈 10). 모두 `ADMIN` 전용이고 쓰기는 `Idempotency-Key`가 필수입니다. 내용을 읽는 경로(편집 시작, 임시 저장 읽기·쓰기, 저장, 충돌 사본)는 요청마다 **관리 범위 AND 열람 ACL**을 판정하고 실패하면 없는 문서와 같은 404입니다. 열람 ACL은 `search.editable_documents`(`allowed_documents`와 같은 SQL 한 곳에서 활성 색인 요구만 뺀 판정, 저장 전 문서와 아직 색인되지 않은 첫 버전을 열려고)입니다. 저장 전 문서를 만든 사람은 부서 소속을 묻지 않습니다(`ORG_ALL` 관리자가 자기 부서가 아닌 부서 폴더에 만든 문서를 첫 저장까지 하려고. 저장해 `READY`가 되면 일반 규칙). 편집 시작·충돌 사본 전환은 편집기가 담을 수 없는 원문(NUL 글자, UTF-8로 쓰면 크기 상한 초과)을 임대 전에 422·413으로 거절하고, 자동 저장은 같은 사용자의 다른 탭이 임대를 쥐고 있으면 쓰지 않고 409 `EDIT_LEASE_LOST`입니다.

| 경로 | 동작 |
| --- | --- |
| `POST folders/{id}/documents/` | 새 문서 만들기(저장 전 `DRAFT`, 버전 없음). `title`(확장자 포함)과 `format`을 형식 표로 대조하고 편집기를 구현한 형식(지금은 켜진 마크다운·텍스트·HTML)만 받습니다. 같은 키 두 번에 문서 하나. 임시 열람 범위는 폴더 기본 범위이고 `DEPARTMENT` 관리자는 `ORG` 폴더에서도 자기 부서입니다 |
| `POST documents/{id}/edit-lease/` | 편집 시작. `Document FOR UPDATE` 뒤 `INSERT ... ON CONFLICT`로 10분 임대를 잡고(같은 사용자의 재시작도 새 토큰), 남이 쥐고 있으면 `read_only: true`로 엽니다. 업로드 PDF·파일 대기 문서는 409 |
| `PUT documents/{id}/draft/` | 자동 저장. `draft_id`·`base_version_id`가 맞을 때만 내 임시 저장을 고치고(옛 탭은 409 `VERSION_CONFLICT`) 토큰이 같을 때만 임대를 연장합니다(0행이면 쓴 내용은 남기고 409 `EDIT_LEASE_LOST`). 새 버전도 색인도 없습니다 |
| `GET documents/{id}/draft/`, `GET documents/{id}/conflict-copy/` | 내 임시 저장·충돌 사본(없으면 404) |
| `POST documents/{id}/save/` | [저장]. `Document FOR UPDATE` 뒤 임대와 "기준 버전 = 최신 버전(활성 아님)"을 비교해 `source = EDITOR` 새 버전과 `QUEUED` 색인 작업(업로드와 같은 길)을 만듭니다. 첫 저장은 `scope` 필수이고 범위 갱신·첫 버전·작업이 한 트랜잭션입니다. 저장 뒤 `draft_id`가 새로 매겨져 같은 임시 저장의 두 번째 [저장]은 409입니다 |
| `POST documents/{id}/draft/conflict-copy/` | 한 트랜잭션에서 내 임시 저장을 `CONFLICT_COPY`로 보존하고 최신 버전 기준의 새 임시 저장을 만듭니다. 이전 사본은 `replace_existing`으로 덮기를 확인한 요청에서만 덮고, 남이 임대를 쥐고 있으면 사본만 보존하고 읽기 전용으로 엽니다 |
| `POST documents/{id}/discard/` | 저장 전 문서 버리기(만든 사람 또는 `ORG_ALL`). 문서와 임대·임시 저장·열람 부서를 한 트랜잭션에서 물리 삭제합니다 |

문서를 지우면(`DELETE documents/{id}/`) 임대와 모든 사용자의 임시 저장(충돌 사본 포함)도 같은 트랜잭션에서 지웁니다. 문서 이름 바꾸기의 확장자 변경은 저장 전이고 버전이 없고 임시 저장에 내용이 없을 때만 됩니다. 마크다운·텍스트는 원문 문자열을 UTF-8 파일 그대로 저장하므로 UTF-8 파일을 열고 저장하면 바이트가 같습니다(CP949 원본만 UTF-8로 바뀝니다). 잠금 순서는 `Document` -> `EditLease` -> `EditorDraft`이고, 폴더 옮기기·지우기는 `Document` 행을 잡지 않아 [저장]과 서로 기다리지 않습니다.

잠정값: 임대 10분(`EDIT_LEASE_SECONDS`, 설계 값), 원문 평문 `schema_version` 1(`EDITOR_SOURCE_SCHEMA_VERSION`), 크기 상한 `min(EDITOR_JSON_MAX_BYTES 2 MiB, 형식별 업로드 상한)`(`config/limits.py`). 원문 평문 편집기만 구현했고 서식·표·슬라이드 편집기는 `converters` 뒤 이슈가 더합니다. 30일 지난 충돌 사본과 저장 전 문서 정리는 이슈 11의 `cleanup_daily`가 합니다(아래 "매일 정리").

시험(이 이슈에서 더함): `test_editing_models.py`(복합 FK, 유일 제약, 문서 물리 삭제 연쇄), `test_search_editable_acl.py`, `test_document_create_api.py`, `test_edit_lease_api.py`, `test_editor_draft_api.py`, `test_edit_save_api.py`, `test_edit_conflict_copy_api.py`, `test_document_discard_api.py`(버리기, 삭제 때 사본 0, 남의 저장 전 이름 0회, 확장자 변경 규칙), `test_edit_concurrency.py`(동시 [저장] 하나만 성공, 편집 시작·충돌 사본 전환 경합, 삭제와 자동 저장·전환 경합, 폴더 옮기기·지우기와 [저장] 경합, 실제 DB 연결 여러 개), `test_edit_flow_e2e.py`(만들기부터 색인 워커까지). PR #31 리뷰 6건은 같은 파일들에 시험을 더했습니다. 경합 시험은 코드를 잠시 망가뜨려(`draft_id` 갱신 제거, [저장]의 `Document` 잠금 제거, 삭제 때 편집 상태 지우기 제거, 임대 가로채기 조건 제거, 확장자 변경의 임시 저장 행 잠금 제거) 실패하는 것을 확인했습니다.

### 매일 정리

`manage.py cleanup_daily` 하나가 만료된 행과 파일을 정해진 순서로 지웁니다(이슈 11, 시스템 아키텍처 8.1). 호스트에서 하루 한 번 부르는 일정(cron이나 systemd 타이머)은 배포 작업이라 이 저장소에 두지 않습니다. 부르는 방법은 아래와 같습니다. 출력은 단계마다 `이름: 지운 개수` 한 줄이고, 한 단계라도 실패하면 뒤 단계를 돌린 뒤 0이 아닌 코드로 끝나며, 다른 실행이 일하는 중이면 아무것도 안 하고 0으로 끝납니다. 이전의 `cleanup_answers`는 이 명령의 첫째·넷째 단계로 합쳤습니다.

```bash
# 예: 호스트 crontab(매일 03:15). 경로와 로그 위치는 배포에서 정합니다.
15 3 * * * cd /srv/kh && docker compose exec -T backend python manage.py cleanup_daily >> /var/log/kh-cleanup.log 2>&1
```

| 순서 | 단계 | 지우는 것 | 기준 | 값의 출처 |
| --- | --- | --- | --- | --- |
| 1 | `in_progress_queries` | 만료된 진행 중 표시 행 | `expires_at` 지남 | 이슈 9 |
| 2 | `demo_visits` | 시연 방문(대화·턴은 연쇄 삭제) | 마지막 활동 24시간 이상이고 진행 중 표시 없음 | D16 |
| 3 | `revoked_conversations` | 철회한 멤버의 대화·턴 | `revoked_at` 30일 이상 | D21 |
| 4 | `spend_reservations` | 고아 지출 예약 | `reserved_at`이 `SPEND_RESERVATION_EXPIRY_SECONDS` 이상 | 이슈 9, D19 |
| 5 | `unsaved_documents` | 저장 전 문서(임시 저장·임대·열람 부서 포함) | 문서 행과 임시 저장이 모두 30일 이상 지났고 버전·살아 있는 임대 없음 | 확장 D26 |
| 6 | `conflict_copies` | 충돌 사본 | 만든 지 30일 이상 | 확장 D58 |
| 7 | `waiting_documents` | 파일 대기 문서(그 문서의 멱등 기록 포함) | 만든 지 24시간 이상 | 확장 D31 |
| 8 | `deleted_documents` | 소프트 삭제 문서(청크·임베딩·버전·작업·임시 저장) | 삭제 24시간 이상, 임대가 살아 있는 `RUNNING` 작업 없음 | 유예는 잠정 |
| 9 | `deleted_folders` | 소프트 삭제 폴더 | 하위 폴더와 문서(소프트 삭제 포함)가 모두 없음 | 5.6절 |
| 10 | `orphan_originals` | 원본·정화 HTML·`tmp/` 파일 | 참조하는 버전이 없고 파일이 24시간 이상 | T25, 나이는 잠정 |
| 11 | `idempotency_records` | 멱등 기록 | 만든 지 7일 이상 | 보존 기간은 잠정 |

8번이 9번보다 먼저(문서 -> 폴더), 10번이 8번 뒤(방금 참조를 잃은 파일을 한 번에)입니다. 값은 모두 `backend/config/limits.py`의 `CLEANUP_*`·`IDEMPOTENCY_RECORD_RETENTION_DAYS`입니다. 문서가 정한 값은 24시간·30일이고, 배치 크기 200·소프트 삭제 유예 24시간·고아 원문 최소 나이 24시간·멱등 보존 7일은 이 이슈가 정한 잠정 값입니다.

안전 규칙: 후보를 읽는 문장과 지우는 일은 따로이므로 모든 삭제는 6.1절의 잠금 순서대로 행을 잠근 뒤 자격 조건을 새 문장으로 다시 읽거나 DELETE 문 안에서 다시 확인합니다(철회 멤버가 선택과 삭제 사이에 재가입하면 대화가 남고, 저장된 초안·덮어쓴 충돌 사본·파일이 도착한 대기 문서·새 하위가 생긴 폴더는 지우지 않습니다). 파일은 `storage.lock_original` 아래에서 참조와 나이를 다시 확인하고, 다른 조직의 버전이 가리켜도 남깁니다. 배치마다 별도 트랜잭션이라 한 트랜잭션이 오래 잠금을 쥐지 않습니다. 두 번 돌려도 같은 실행끼리 겹쳐도 안전합니다(세션 advisory lock으로 한 번에 한 실행만 일합니다).

시험(이 이슈에서 더함): `test_cleanup_limits.py`(기준 값, 인덱스), `test_cleanup_conversations.py`(방문 23시간 대 25시간, 철회 29일 대 31일, 진행 중 행, 재가입 경합), `test_cleanup_drafts.py`(저장 전 30일, 충돌 사본 30일, 파일 대기 24시간, 자동 저장·저장·덮어쓰기·파일 도착 경합), `test_cleanup_documents.py`(FK 순서, 워커 임대, 동시 정리), `test_cleanup_folders.py`(문서 -> 폴더, 선택 뒤 생긴 문서·하위), `test_cleanup_originals.py`(참조·나이·공유 파일·접수 경합), `test_cleanup_idempotency.py`, `test_cleanup_daily.py`(순서, 단계마다 지울 행 하나와 남을 행 하나, 두 번 실행, 겹친 실행, 단계 실패, 정산과 겹친 예약 회수). 재확인과 잠금 시험은 코드를 잠시 망가뜨려(DELETE 문의 재확인 제거, 행 잠금 제거, 참조 확인 제거, 순서 뒤집기, 실행 잠금 제거) 실패하는 것을 확인했습니다.

실패 보고: 단계 안 항목 하나의 DB 오류(무결성 위반, 교착, 잠금 시간 초과)는 그 항목만 건너뛰고 로그(`kh.cleanup`)에 남기며 센다. 출력은 `deleted_documents: 3 (failed items: 2)`처럼 개수를 그대로 쓰고 뒤에 건너뛴 수를 붙이며, 명령은 모든 단계를 돈 뒤 0이 아닌 코드로 끝납니다. 후보는 `(정렬 시각, id)` 키셋으로 읽고, 고아 원문은 걷기 전에 참조 키 집합을 한 번 읽어 거기 없는 파일만 잠금 아래 DB로 다시 확인합니다. 시연 방문 정리와 질의 시작이 겹치면 질의 시작이 방문 행을 잠그고 확인해 정리가 먼저 지웠다면 401(만료된 시연 세션과 같음)입니다.

알려진 한계: `UploadBatch` 행은 지우지 않습니다(문서가 모두 정리돼도 묶음 요약 행이 남고, 늘어나는 속도가 느리다). 저장소 디렉터리는 비워도 지우지 않습니다. `ViewAsAudit` 365일 정리는 2단계 표가 생길 때 더합니다. 원본 파일 훑기는 파일마다 DB 한 번을 쓰므로 파일이 수십만 개가 되면 단계를 나눠야 합니다.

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
| `pipeline.py` | `process(format, path)`: parse, to_html, 정화, 정합 검사, 청킹 한 줄(색인 워커의 파싱 자식 프로세스가 부릅니다) |

PDF 파서는 처리한 쪽의 캐시를 비우고 쪽 객체를 버립니다(`flush_cache()`, `pdf.pages[i] = None`, 0단계 측정 기록 2절). 메모리 수치는 `library/formats/pdf.py`, `tests/test_formats_pdf_memory.py`와 같은 표기입니다. 0단계 측정 기록(extract_text_lines, 300쪽)은 쪽 객체 버림 80 MiB, `flush_cache()`만 857 MiB, 정리 없음 1,365 MiB이고, 이 구현(extract_words)을 이슈 4가 합성 100쪽의 VmHWM으로 다시 잰 값은 버림 51.2 MiB, `flush_cache()`만 51.2 MiB, 정리 없음 449.1 MiB입니다. `tests/test_formats_pdf_memory.py`가 150 MiB 상한으로 정리 없음을 막고, 쪽 객체 버림만 빠지는 회귀는 쪽 객체 생존 시험(`test_formats_pdf.py`)이 막습니다. 시험용 합성 PDF는 `tests/format_samples.py`가 만들고(ReportLab 내장 CJK 글꼴, 가상 회사 새봄유통), 큰 파일은 저장소에 넣지 않습니다. 청크 글자 수 상한 `CHUNK_MAX_CHARS`(800)는 잠정 값이고 이슈 18에서 정합니다.

### 검증과 평가(이슈 18)

`evaluation` 앱이 가상 코퍼스, 평가셋, 검색 평가 관문(CI), 설정 비교, 생성 평가(수동), 정적 리포트를 맡습니다. 이 PR은 **단계 A**(하네스와 명령을 가짜·녹화 재생으로 다 만들고 초록으로 만든 상태)이고, 사용자가 진짜 키로 한 번 녹화·평가한 뒤 **단계 B**(녹화 벡터와 직전 기록을 커밋하고 확정 값을 설정에 넣는 일)가 이어집니다. 이 이슈에서 진짜 Voyage·Claude API는 한 번도 부르지 않았습니다.

| 구성 | 위치 | 내용 |
| --- | --- | --- |
| 시드 코퍼스 | `backend/evaluation/corpus/` | 가상 새봄유통·한빛유통 문서 86건(PDF 18·md 36·txt 32. 핵심 27건은 손으로, 방해 문서 59건은 `distractors.py`가 결정적으로 생성). 구매팀·영업팀 부서 한정 문서, 다른 조직 문서, 국내·해외 출장·계약서 10년 대 구매 요청서 5년 같은 방해 문단, 지시를 주입한 공지(`notice`), 볼 수 없는 문서의 canary(`카나리아-...`)가 있습니다. PDF는 reportlab `invariant=1`로 같은 바이트를 내고 커밋합니다(`python -m evaluation.corpus.build_pdfs`, 운영 이미지에는 reportlab이 없어 시드 명령은 커밋된 파일만 씁니다) |
| 평가셋 | `backend/evaluation/data/eval_set.json` | 버전이 붙은 데이터 파일. 30건(답변 가능 20: md 7·txt 6·pdf 7, 근거 없음 5, 권한 밖 5: 같은 조직 타 부서 3·타 조직 2), 공격형 탐침 10건(30건과 따로 집계), 후속 질문 묶음 20건(지시어 6, 이전 청크로만 3, 주제 전환 3, 범위 밖 2, 재색인 2, 저장 턴의 권한 밖 청크 2, 이전 질문 주입 2). 정답은 청크 ID가 아니라 (문서, 버전, 문단 글자, 위치)입니다 |
| 녹화 벡터 | `backend/evaluation/recorded/embeddings.jsonl.gz`(단계 B에 커밋) | `KH_EMBEDDING_BACKEND=recorded`가 재생합니다. 키는 (input_type, 입력 글 sha256), 없는 키는 가짜로 대신하지 않고 `re-record needed`로 실패합니다 |
| 검색 평가 관문 | `manage.py eval_retrieval --gate` | 전체 Recall@5 80% 이상 AND 형식마다 80% 이상(형식당 5건 이상) AND 직전 기록(`evaluation/baseline/retrieval_record.json`)보다 질의별로 낮지 않음 AND 누출 0건(후보, 탐침, 조립한 모델 입력 60질의) |
| 키워드 진단 | `manage.py eval_retrieval --gate --diagnose-keywords` | 관문과 같은 녹화 재생에 더해, 답변 가능 질의마다 질의 낱말, 낱말별 청크 수(ACL 조각 위에서 셈), `keyword_hits`, 정답 청크의 키워드·벡터·RRF 순위를 `results/keyword_diagnosis.json`·`.md`에 씁니다(이슈 43). 잡음을 보는 도구이고 판정에는 쓰지 않습니다 |
| 설정 비교 | `manage.py eval_retrieval --sweep` | 청크 크기(400·800·1200) x 후보 수(20·30·50) x RRF 상수(20·60·100), 벡터 단독 기준선(참고), τ 곡선과 제안, 후속 질문 질의 구성(현재 + 직전 대 현재만). 값을 고르지 않고 표와 제안만 냅니다 |
| 생성 평가 | `manage.py eval_generation` | 수동. effort 비교, 전체 실행, T=1..5 묶음, 비용 분포와 일일 상한·세션 한도·T·P·effort 제안, 사람 점수표 |
| 리포트 | `manage.py eval_report` -> `backend/evaluation/report/index.html` | 외부 자원·스크립트 없는 한 파일(질의별 기대 대 실제, 형식별 표, 직전 기록 비교, 벡터 단독, 탐침, 설정 비교, 생성 지표, 출처) |

**CI가 하는 일.** 단계 A(녹화 파일이 없는 지금): `검색 평가 관문` 단계가 `NO RECORDED VECTORS YET ... NOT evaluated`를 크게 알리고(Actions 경고 주석 포함) 건너뜁니다. 관문이 통과한 것처럼 보이지 않게 결과 파일에도 `evaluated: false`를 적습니다. 그래도 평가 코드, 관문 판정, 의도적으로 낮춘 fixture가 실패하는 것, 재생 경로 끝까지(가짜 벡터로 만든 녹화 파일), 모든 누출 검사는 `pytest`가 매 PR 확인합니다. 단계 B(녹화 파일이 커밋된 뒤): 같은 단계가 녹화 벡터를 재생해(외부 호출 0회, 비밀값 없음) 위 관문을 실제로 판정하고 실패하면 CI가 실패합니다. 파일이 있는데 코퍼스·청크 규격·질의와 맞지 않으면(빠진 입력이 있으면) `re-record needed`로 실패합니다. OPEN-08의 `actions/cache` 원안은 이 녹화 벡터로 대체했습니다.

**녹화 파일 형식**: gzip UTF-8 JSON 줄. 첫 줄 머리글 `{"kh_recorded_embeddings": 1, "model", "dimensions": 1024, "dtype": "f32"|"f16", "count", "recorded_at"}`, 다음 줄마다 `{"t": "document"|"query", "h": 입력 sha256, "v": 리틀엔디언 부동소수 배열의 base64}`. (t, h) 순으로 정렬하고 gzip 시각을 0으로 두어 같은 입력은 같은 바이트입니다. 크기 추정(청크 크기 3종, 문서 입력 355개 + 질의 77개 = 432벡터): float32 약 2 MB(base64 432 x 5,461자를 gzip한 뒤, 벡터는 거의 압축되지 않음), `--dtype f16`이면 약 1 MB(코사인 오차 약 1e-4). 가짜 벡터로 만든 증명 파일은 112 KB였습니다. 정확한 크기는 녹화 뒤 `record_embeddings`가 출력합니다.

**Voyage 약관 확인(2026-12-13)**: Voyage AI Terms of Service(https://www.voyageai.com/tos, `Last Updated: October 29, 2026`) 3절 "Content and Models": "You retain ownership of all data and other information you provide to Voyage AI or otherwise load into the Service". 입력 글의 소유는 사용자에게 있다는 조항이고, 임베딩 출력의 재배포나 공개 저장소 게시를 허용하거나 금지하는 문장은 읽은 범위에서 찾지 못했습니다(9절 "Other Restrictions"도 서비스 접근 방식과 부정 사용에 관한 것). Voyage 문서 FAQ(https://docs.voyageai.com/docs/faq)는 "The embeddings you generate from the standalone APIs can be stored in any database you choose."라고 하지만 저장에 관한 문장이고 공개 게시는 말하지 않습니다. **결론: 명확하지 않습니다(허용도 금지도 명시되지 않음).** 이 코퍼스는 전부 가상 문서라 입력 쪽 문제는 없고 벡터에서 원문을 복원하기는 어렵지만, 커밋 전에 사용자가 판단하세요(공개가 꺼림칙하면 비공개 저장소나 `actions/cache` 방식으로 바꿀 수 있고, 재생 백엔드는 파일 경로만 바뀝니다). 키가 MongoDB Atlas 모델 API 키이므로 MongoDB 쪽 약관(https://www.mongodb.com/legal/terms-of-use)도 있지만 Voyage 임베딩 출력에 관한 문장은 찾지 못했습니다.

#### 증거 표(KH01·KH03·KH04·OP01, 이슈 18)

시험은 모두 네트워크를 쓰지 않습니다. 명령은 PowerShell과 POSIX가 같습니다(스택을 띄운 저장소 루트). 시간은 이 PC(Docker Desktop, 다른 컨테이너와 CPU 공유)에서 잰 값이고 CI는 더 빠를 수 있습니다. cold는 이미지를 막 빌드하고 컨테이너를 처음 띄운 직후 첫 실행, warm은 바로 다시 실행한 값입니다.

| 검증 | 시험(파일) | 건수 | 증명하는 것 | 명령 |
| --- | --- | --- | --- | --- |
| KH03 | `test_evaluation_gate.py` | 13 | 전체 80%·형식마다 80%·형식당 5건·직전 기록 질의별 비교·누출 0, 정확히 80%는 통과하고 그 아래는 실패, **의도적으로 낮춘 md fixture가 실제 코퍼스에서 관문을 실패시킴** | `docker compose exec -T backend pytest tests/test_evaluation_gate.py` |
| KH03 | `test_search_words.py`, `test_evaluation_keyword_diagnosis.py` | 94, 4 | 키워드 낱말 정규화(조사·어미 떼기, "마을"·"가을"·"이사"·"회의"·"한도" 같은 명사 보존, 영문 머리 + 조사, 코드 보존, 의문사·활용형만 불용어이고 "이전"·"이상"·"미리"·"간이"·"내과" 같은 내용어는 보존, 상한은 정규화 뒤), 질의별 진단 표 | `docker compose exec -T backend pytest tests/test_search_words.py tests/test_evaluation_keyword_diagnosis.py` |
| KH03 | `test_evaluation_retrieval.py`, `test_evaluation_sweep.py` | 11, 5 | Recall@5(전체·형식별), 벡터 단독 기준선, 후보 밖 문서의 누출 판정, 후속 질문 질의 구성 비교, τ 곡선과 제안, 설정 격자 | `docker compose exec -T backend pytest tests/test_evaluation_retrieval.py tests/test_evaluation_sweep.py` |
| KH03 | `test_evaluation_runner.py` | 7 | CI 관문 본체: 녹화 파일이 없으면 평가하지 않는다고 알리고 0으로 끝남, 입력이 빠지면 `re-record needed`로 실패, 가짜 녹화로 재생 경로 끝까지, 낮춘 fixture 실패 | `docker compose exec -T backend pytest tests/test_evaluation_runner.py` |
| KH03 | `test_embeddings_recorded.py`, `test_evaluation_record.py` | 17, 10 | 녹화 벡터 재생(없는 키는 가짜로 대신하지 않음), 파일 형식, 모든 청크 크기와 질의가 녹화 계획에 들어 있음, 확인 플래그 없이 호출 0회, 키가 출력에 없음 | `docker compose exec -T backend pytest tests/test_embeddings_recorded.py tests/test_evaluation_record.py` |
| KH03 | `test_evaluation_corpus.py`, `test_evaluation_dataset.py`, `test_evaluation_world.py` | 13, 12, 9 | 코퍼스 86건(PDF는 같은 바이트로 재생성), 평가셋 30·탐침 10·후속 20과 형식당 5건, 정답 문단이 코퍼스에 유일하게 있음, 업로드·색인 경로, ACL SQL이 목록 기반 기대값과 같음 | `docker compose exec -T backend pytest tests/test_evaluation_corpus.py tests/test_evaluation_dataset.py tests/test_evaluation_world.py` |
| KH03 | `test_evaluation_generation.py`, `test_generation_anthropic.py`(+3) | 23, 59 | 지출 상한(호출 직전 최악 비용), 원 답변 기계 채점, 효과 설정 쌍, T 묶음, 이어서 하기, 제안, 점수표, 키가 출력에 없음 | `docker compose exec -T backend pytest tests/test_evaluation_generation.py tests/test_generation_anthropic.py` |
| KH01 | `test_evaluation_leakcheck.py`, `test_evaluation_pipeline_run.py` | 4, 8 | 평가셋 30·탐침 10·후속 20을 실제 파이프라인으로 돌려 모델 입력과 응답에 금지 문자열(canary, 볼 수 없는 문서의 제목·청크 ID) 0건, ACL을 일부러 우회하면 잡힘 | `docker compose exec -T backend pytest tests/test_evaluation_leakcheck.py tests/test_evaluation_pipeline_run.py` |
| KH01·N1 | `test_n1_revocation_matrix.py` | 15 | 기능정의서 단언 8개를 철회 방식 2가지(문서 삭제, 부서 소속 제거)와 남의·다른 조직·다른 방문 세션의 대화 ID 3가지로. 생성 도중 철회 경합은 `test_answers_pipeline_followup.py`의 Revoking 시험이 맡음 | `docker compose exec -T backend pytest tests/test_n1_revocation_matrix.py` |
| KH03 리포트 | `test_evaluation_report.py` | 7 | 외부 자원·스크립트 없는 HTML, 질의별 기대 대 실제, 이스케이프 | `docker compose exec -T backend pytest tests/test_evaluation_report.py` |
| OP01 | `test_seed_corpus.py` + CI 단계 `시드 코퍼스와 첫 인용 위치(OP01)` | 4 | 키 없는 fixture에서 시드 코퍼스를 올리고(두 번째 실행은 아무것도 안 바꿈) 질의 SSE의 첫 인용에 위치 라벨이 있음 | `docker compose exec -T backend pytest tests/test_seed_corpus.py` |

OP01 재현(PowerShell·POSIX 공통, 키 없는 가짜 모드):

```bash
docker compose exec -T -e DJANGO_DEBUG=1 backend python manage.py seed_demo
docker compose exec -T backend python manage.py seed_corpus
docker compose exec -T backend python manage.py smoke_query --skip-upload --question "구매팀장이 승인할 수 있는 발주 금액은 어느 범위인가요?"
```

시간(cold는 첫 실행, warm은 바로 다시 실행. 이 PC는 다른 컨테이너와 CPU를 나눠 쓰는 중이라 CI 러너보다 느립니다):

| 무엇 | cold | warm | CI(GitHub 러너, 같은 커밋) |
| --- | --- | --- | --- |
| `seed_corpus`(문서 86건: 업로드, 파싱 자식 프로세스, 임베딩, 활성 전환) | 약 5분(이 PC, 시험과 동시 실행 중) | 5초(이미 있으면 아무것도 안 바꿈) | 위 OP01 단계 전체(두 번 실행 + 스모크) 1분 20초 |
| `eval_retrieval --gate`(가짜 녹화 파일로 재생 경로 끝까지: 세계 만들기 + 평가 + 벡터 단독 + 모델 입력 누출 60질의) | 23초 | 21초 | 녹화 파일이 없는 단계 A는 2초(평가 안 함) |
| `eval_retrieval --sweep`(27개 설정 + 벡터 단독 + τ) | 1분 44초 | - | - |
| `eval_generation`(가짜 공급자, `--limit 2`, 20회) | 16초 | - | - |
| 백엔드 전체 `pytest`, 직렬(이슈 47 전, 2,338건) | 22분 32초(2026-12-14, 시험 안 비밀번호 해시 3,200회가 656초) | - | 19분 33초(백엔드 테스트 단계 1,173초, job 전체 약 24분) |
| 백엔드 전체 `pytest`, 직렬(시험 전용 빠른 해시, 2,342건) | 11분 4초~11분 46초(2회) | - | - |
| 백엔드 전체 `pytest -n 4`(병렬, 2,342건, 이 PC 24코어) | 3분 23초~3분 49초(연속 3회) | - | 4분 34초(`-n 4`, run 49235962746: 백엔드 테스트 단계 274초, 시험 2,342건 269.87초, job 전체 9분 16초) |

#### 사용자가 실행하는 명령(진짜 API는 사용자만 부릅니다)

네 단계이고 앞 단계의 결과 파일이 다음 단계의 입력입니다. 모든 명령은 저장소 루트에서 실행하고 키를 출력하지 않습니다. (각 명령은 `--confirm-...` 플래그가 없으면 추정치만 출력하고 아무것도 보내지 않습니다.)

**0. 진짜 키로 스택 시작(가짜를 강제하지 않음).** `.env`에 `VOYAGE_API_KEY`와 `ANTHROPIC_API_KEY`가 있어야 합니다(`KH_EMBEDDING_BACKEND`·`KH_GENERATION_BACKEND`는 비워 둠). 평가 명령은 이 값들을 컨테이너 환경에서 읽습니다.

```powershell
# Windows PowerShell
docker compose up --build --detach --wait
```
```bash
# POSIX
docker compose up --build --detach --wait
```

**1. 임베딩 녹화(Voyage 호출).** 문서 입력 355개와 질의 77개(글자 160,556자, 추정 토큰 약 8만~16만, 출력되는 추정치가 정본)를 **작은 배치로 나눠 천천히** 보냅니다. 기본값은 배치당 8,000자 이하, 배치 22회, 배치 사이 21초 대기라 **약 8분**(대기 합계 441초 + 요청 시간)입니다. HTTP 429가 나면 60초 기다렸다 같은 배치를 다시 보내고(배치마다 최대 5번), 공급자가 알려 준 이유(응답 본문의 `detail`, 200자 이내, 키 제외)를 출력합니다. 중간에 멈춰도 받은 벡터는 `출력 경로.partial`에 남고 같은 명령에 `--resume`을 붙이면 이어서 받습니다(계획 sha256과 모델이 같을 때만. 끝나면 지웁니다). 첫 실제 실행이 배치 128개·약 16만 자를 한꺼번에 보내다 HTTP 429로 실패해 넣었습니다. 비용은 Voyage 계정 요금제의 임베딩 단가 x 토큰이라 1센트 안팎일 것으로 보지만 단가를 확인하지 못했습니다(무료 구간이 있을 수 있음).

**속도 상한은 확인하지 못했습니다.** Voyage 문서(https://docs.voyageai.com/docs/rate-limits, 2026-12-13 확인)는 사용 등급 1(결제 수단 등록) 계정의 voyage-4 기본 상한을 분당 8M 토큰·2,000 요청으로 적습니다. 결제 수단이 없는 계정의 상한은 그 문서에 없고, 지금 계정의 상한은 알 수 없습니다. 그래서 기본값이 보수적입니다. 429 설명에 상한이 나오면 옵션으로 조절하세요: `--batch-max-chars`(배치 글자 수), `--batch-max-texts`, `--pause-seconds`(배치 사이 대기), `--rate-limit-wait-seconds`(429 뒤 대기), `--max-rate-limit-retries`(429 재시도 횟수). 먼저 확인 플래그 없이 돌리면 배치 수와 예상 시간을 보여 줍니다.

```powershell
docker compose exec -T backend python manage.py record_embeddings --dtype f16
docker compose exec -T backend python manage.py record_embeddings --confirm-voyage-calls --dtype f16
# 중간에 멈췄다면(429 등) 받은 것은 남아 있으니 같은 명령에 --resume
docker compose exec -T backend python manage.py record_embeddings --confirm-voyage-calls --dtype f16 --resume
```
```bash
docker compose exec -T backend python manage.py record_embeddings --dtype f16
docker compose exec -T backend python manage.py record_embeddings --confirm-voyage-calls --dtype f16
# 중간에 멈췄다면(429 등) 받은 것은 남아 있으니 같은 명령에 --resume
docker compose exec -T backend python manage.py record_embeddings --confirm-voyage-calls --dtype f16 --resume
```

**2. 검색 비교와 관문 확인(외부 호출 0회).** 약 3~6분.

```powershell
docker compose exec -T backend python manage.py eval_retrieval --sweep
docker compose exec -T backend python manage.py eval_retrieval --gate --write-record --force-record
```
```bash
docker compose exec -T backend python manage.py eval_retrieval --sweep
docker compose exec -T backend python manage.py eval_retrieval --gate --write-record --force-record
```

**3. 생성 평가(Claude 호출).** 계획 210회(효과 설정 비교 60 + 전체 50 + T 묶음 100), 호출당 약 6~15초라 약 21~52분(순차), 어림 비용 약 $2.2(입력 글자당 1토큰·출력 400토큰 가정이고 adaptive thinking 설정은 출력이 더 클 수 있음), 최악 비용 약 $6.3(앱의 지출 예약과 같은 최악 추정, 실제 요청 글자 수로 계산). `--max-spend-usd`는 **이 결과 디렉터리의 누적 상한**입니다: 호출 직전에 "누적 지출(`--resume`이면 앞선 실행이 `generation_calls.jsonl`에 남긴 비용의 합 포함) + 그 호출의 최악 비용"이 상한을 넘으면 멈추고, 계획 출력에 이미 쓴 금액과 남은 한도를 보여 줍니다. 처음에는 `--limit 2`로 시험 삼아 돌려 보세요(20회, 약 $0.2). 계획 출력만 보려면 확인 플래그를 빼고 돌립니다.

```powershell
docker compose exec -T backend python manage.py eval_generation --limit 2 --max-spend-usd 1 --confirm-anthropic-calls --results-dir /tmp/eval-trial
docker compose exec -T backend python manage.py eval_generation --max-spend-usd 4 --confirm-anthropic-calls
```
```bash
docker compose exec -T backend python manage.py eval_generation --limit 2 --max-spend-usd 1 --confirm-anthropic-calls --results-dir /tmp/eval-trial
docker compose exec -T backend python manage.py eval_generation --max-spend-usd 4 --confirm-anthropic-calls
```

누적 한도에 닿아 멈추면 같은 결과 디렉터리에 누적 한도를 올려(예: 4로 멈췄고 2를 더 쓰려면 6) `--resume`으로 이어서 돌립니다. 새 한도에서 이미 쓴 금액을 뺀 만큼만 더 씁니다(끝난 호출은 다시 보내지 않습니다). 첫 전체 실행의 결과가 공개 수치이므로 결과가 있는 디렉터리에 `--resume` 없이 다시 쓰지 않습니다(명령이 거절). 프롬프트를 바꾸면 전체를 다시 실행합니다.

**4. 결과 파일을 저장소로 복사.** compose는 백엔드 코드를 바인드 마운트하지 않으므로(코드는 이미지 안, 볼륨은 원본 저장소뿐) 컨테이너 안에 쓴 파일을 `docker compose cp`로 꺼냅니다. 컨테이너를 지우거나 이미지를 다시 빌드하기 전에 꺼내세요.

```powershell
docker compose cp backend:/app/evaluation/recorded/embeddings.jsonl.gz backend/evaluation/recorded/embeddings.jsonl.gz
docker compose cp backend:/app/evaluation/baseline/retrieval_record.json backend/evaluation/baseline/retrieval_record.json
docker compose cp backend:/app/evaluation/results/. backend/evaluation/results/
```
```bash
docker compose cp backend:/app/evaluation/recorded/embeddings.jsonl.gz backend/evaluation/recorded/embeddings.jsonl.gz
docker compose cp backend:/app/evaluation/baseline/retrieval_record.json backend/evaluation/baseline/retrieval_record.json
docker compose cp backend:/app/evaluation/results/. backend/evaluation/results/
```

그 뒤 main 세션이 결과 파일(`results/retrieval_sweep.*`, `generation_*`)을 읽어 값(청크 크기, 후보 수, RRF 상수, τ, T, P, effort, 일일 상한, 세션 한도)을 `config/limits.py`에 넣고 `manage.py eval_report`로 리포트를 다시 만들어 커밋합니다. 코드 변경은 없습니다.

**사람이 채점하는 지표**: 정확 응답률(정답인가)과 핵심 주장 근거(핵심 주장을 실제 인용이 받치는가)는 `results/scoring_sheet.csv`에 호출마다 한 줄로 나옵니다. 기계가 채점하는 지표: 유효 인용 100%, 정답 근거(버전·위치·문단) 인용 여부, 보류 10/10, 누출 0건, 인용 없는 주장 블록 비율(허용된 연결 글은 `glue_blocks`, 인용 문단이 뒷받침하는 같은 문장 조각은 `supported_blocks`로 따로 셉니다)과 그로 인한 근거 전용 전락 수(OPEN-09), 응답 모델(fallback 감지).

**저장된 응답 재채점**(이슈 49, 새 API 호출 없음): `docker compose exec backend python manage.py eval_rescore <generation_calls.jsonl> [--follow-up-only|--exclude-follow-up] [--json 경로]`가 기록의 `raw_parts`로 인용 대조를 다시 돌려 통과로 바뀐 호출 수와 새로 받아들인 조각(커버리지, 글자 수)을 보여 줍니다. 기록에 보낸 문단이 없어 인용 본문 `cited_text`를 지원 글로 삼습니다. 2026-12-14 후속 질문 재측정 100회에서 인용 대조 실패 25회 중 7회가 통과로 바뀌고(받아들인 조각 12개) 후속이 아닌 기록 90회의 실패 5회는 그대로입니다. 규칙은 인용 조각 바로 옆의 인용 없는 조각이 그 인용 문단 하나에서 글자 그대로 옮긴 글일 때만 받습니다(NFC만 쓰고 호환 정규화는 쓰지 않아 위첨자·전각 글자가 같은 글로 접히지 않음, 공백 토큰 단위 일치, 조각 끝은 쉼표만 무시, 앞의 "네,"·"예,"만 뗌, 열 앞 같은 문장에 부정어가 있으면 거절, 문장 끝은 강조 표시·서식 문자를 걷어 내고 판정). 바꿔 쓴 글은 받지 않습니다(낱말 유사도로는 정직한 바꿔 쓰기와 뜻을 뒤집은 글을 가르지 못합니다). 보증은 출처 연결(그 말이 독자가 열어 볼 인용 문단에 있다)이지 문단 뜻과 같다는 것까지는 아닙니다. 인용 조각 자신의 글과 인용 문단의 대조는 없고, #42의 12자 이하 연결 글 규칙이 먼저 적용됩니다.

### 배포

서버 한 대(SmartFlow ERP와 같은 EC2)에 Docker Compose로 올립니다. `compose.yaml` 위에 `compose.prod.yaml`을 겹치면 GHCR 이미지(태그 필수), 호스트 포트 없음, 외부 Docker 네트워크 `portfolio-edge`(별칭 `kh-backend`, `kh-frontend`, DB와 워커는 붙이지 않음), 재시작 정책, 운영 값이 적용됩니다. 배포는 GitHub Actions의 Deploy 워크플로를 수동으로 실행해 시작합니다(main push로는 배포하지 않습니다). 이미지는 Actions가 빌드해 GHCR에 올리고 SSM Run Command가 서버에서 `deploy/deploy.sh`를 실행합니다. 배포 전 DB 스냅샷, smoke(시드 질문을 차례로 물어 하나가 `answered`), 실패 시 직전 이미지로 되돌리기, 매일 백업(DB 덤프와 원본 문서 묶음, S3, 7일), 매일 정리와 점검 워크플로, 복원 연습, 처음 한 번 하는 AWS와 서버 준비는 [deploy/README.md](deploy/README.md)에 있습니다. 호스트 이름, 인스턴스 ID, 역할 ARN, 버킷 이름은 저장소에 적지 않고 GitHub Secrets와 서버 `.env`에 둡니다.

### 포트

호스트 포트는 `.env`의 `KH_FRONTEND_PORT`(기본 3300)와 `KH_BACKEND_PORT`(기본 8300)로 바꿉니다. 둘 다 `127.0.0.1`에만 열립니다. 같은 PC에서 SmartFlow ERP Compose(3000, 3100, 80, 443, 8080, 8443)와 함께 띄워도 겹치지 않게 골랐습니다. 데이터베이스 포트는 호스트에 열지 않습니다. 프런트엔드 포트를 바꾸면 `.env`의 `DJANGO_CSRF_TRUSTED_ORIGINS`도 같은 포트로 바꿉니다. 프런트엔드가 `/api/v1/`을 백엔드로 프록시할 때 Host가 `kh-backend:8000`으로 바뀌어서, 브라우저 주소를 신뢰 Origin으로 두지 않으면 POST가 CSRF 검사에서 막힙니다.

`.env.example`의 값은 로컬 전용 가상 값입니다. `.env`는 Git에 올라가지 않습니다. 실제 비밀값을 넣어 공유하지 않습니다.

## 테스트

스택을 띄운 상태에서 실행합니다.

```bash
# 백엔드 테스트(pytest). 테스트용 DB를 새로 만들고 마이그레이션을 적용한 뒤 돕니다. 기본은 단일 프로세스입니다. 시험 실행에서만 비밀번호 해시를 빠른 MD5로 바꿉니다(tests/conftest.py). 운영 설정은 Django 기본 해시이고 tests/test_password_hashers.py가 지킵니다.
docker compose exec backend pytest

# 병렬(pytest-xdist). 작업자마다 test_knowledgehub_gw0, gw1... 데이터베이스를 따로 만들고 CI는 -n 4와 느린 시험 15건 표시(--durations=15)를 씁니다.
# 작업자 수는 pytest.ini에 두지 않습니다(-n auto는 코어 수만큼 띄워 DB 연결이 늘어납니다). PostgreSQL max_connections 100에는 작업자 4개에서 최대 17연결이었습니다.
docker compose exec backend pytest -n 4 --durations=15

# 마이그레이션 누락 검사
docker compose exec backend python manage.py makemigrations --check --dry-run

# 프런트엔드(Node.js 24 이상이 필요합니다)
cd frontend
npm ci
npm test
npm run test:stall
npm run typecheck
npm run build
```

`npm run test:stall`은 같은 시험을 0ms 타이머를 건 직후 3ms를 태우는 setup(`frontend/vitest.stall.setup.ts`)과 함께 다시 돌립니다. 프로세스가 CPU를 잠깐 잃을 때 생기는 순서를 일부러 만들어 부하가 없는 실행에서는 가끔만 드러나는 시험 불안정을 매번 드러냅니다.

- `findBy*`와 `waitFor`는 조건이 맞은 시점까지만 보장합니다. 그 렌더의 `useEffect` 결과(포커스 이동, 타이머 등록)는 그 뒤에 옵니다.
- 그래서 effect의 결과는 `await waitFor(() => expect(document.activeElement).toBe(title))`처럼 그 조건을 기다려 확인합니다.
- `setInterval`을 가짜로 둔 동안에는 Testing Library의 `waitFor`가 DOM이 바뀔 때만 다시 확인합니다. `vi.waitFor`는 가짜 타이머가 켜져 있으면 확인할 때마다 가짜 시간을 50ms 돌립니다. 그래서 시간을 세는 시험에서는 가짜 시간을 건드리지 않는 방법(진짜 타이머로 조건을 확인하는 반복)으로 조건을 기다립니다.

CI(`.github/workflows/ci.yml`)는 같은 검사를 돌립니다. 먼저 PG 이미지를 빌드하고, `docker compose up --wait` 뒤에 health ready 스모크를 확인합니다.

배포 꾸러미(이슈 19)의 시험은 스택 없이 돕니다(필요: docker compose 2.24.4 이상, jq, curl, python3). 스크립트는 가짜 docker, git, aws와 가짜 KH 서버(`deploy/tests/fake_kh_server.py`)로 시험하고 실제 AWS와 GHCR에는 요청하지 않습니다.

```bash
bash deploy/tests/run_all.sh                    # 아래 표의 시험을 모두 실행(CI의 deploy job과 같음)
bash deploy/tests/test_backup_restore_stack.sh  # 떠 있는 스택(seed_demo 뒤)에서 백업, 복원 끝까지(S3만 가짜)
```

| 시험 | 확인하는 것 |
| --- | --- |
| `test_compose_prod.sh` | 필수 변수 누락 시 config 실패, 호스트 포트·`mem_limit`·bind mount 없음, edge 네트워크는 backend와 frontend만, 별칭, 재시작 정책, 정지 유예 시간 |
| `test_check_prod_image.py`, `check_prod_image.py` | 운영 이미지에 INSTALLED_APPS의 앱 COPY 누락이 없는지, 비루트, pytest·시험 코드 없음, 배포가 쓰는 관리 명령 |
| `test_deploy.sh` | 잠금, 스냅샷, 순서, smoke 실패 시 되돌리기, 첫 배포 실패, 이미지 정리 |
| `test_smoke.sh` | 가짜 서버로 성공과 실패 경로(KH가 아닌 응답, 로그인 실패, 근거만 있는 응답, 인용 404, 원본 404, 시드 질문을 차례로 묻는 경로와 사유별 안내) |
| `test_backup.sh`, `test_restore.sh` | 날짜 표시가 같은 덤프와 묶음 한 짝, S3 삭제 없음, 실패 경로, 임시 DB 복원과 정리 |
| `test_health_check.sh`, `test_ssm_run.sh`, `test_ops_scripts.sh` | 점검 문턱, SSM 실행기, 정리와 첫 시드 스크립트 |
| `test_cfn_template.py` | CloudFormation 템플릿 구조(역할 하나, aud와 sub 정확 비교)와 저장소에 실제 값이 없는지 |


## 구성

```text
backend/    Django 프로젝트(config: 문제 응답, 예외 처리, 페이지네이션)와 앱 7개
            organizations, library, search, answers, conversations, evaluation, idempotency
            answers 앱: 질의 처리(`service.py`), 응답 커밋(`commit.py`), SSE·처리 스레드(`stream.py`), 인용 대조(`verify.py`), 모델 입력 조립(`assemble.py`), 지출(`spend.py`), 진행 중 표시(`inprogress.py`), 공급자(`providers/`: SDK 어댑터, 가짜, 백엔드 고르기)
            evaluation 앱(이슈 18): 시드 코퍼스(`corpus/`, 86건), 평가셋(`data/eval_set.json`), 평가 세계(`world.py`: 코퍼스를 업로드·색인 경로로 올림), 검색 평가(`retrieval.py`, 관문 `gate.py`, 설정 비교 `sweep.py`, 키워드 진단 `keyword_diagnosis.py`, 모델 입력 누출 `leakcheck.py`, CI 실행 `runner.py`), 녹화 계획과 실행(`record_plan.py`, `recording.py`), 생성 평가(`generation.py`), 정적 리포트(`report.py`), 관리 명령 `seed_corpus`·`record_embeddings`·`eval_retrieval`·`eval_generation`·`eval_report`
            library 안 패키지: folders(폴더 모델·서비스·API), formats(형식 레지스트리·위치·형식 모듈·`GET formats/`), documents(문서·버전·작업·청크 모델, 접수, 원본 저장소), upload_batch(묶음 모델·등록·요약·취소), indexing(색인 워커: 가져오기·임대·파싱 자식 프로세스·청크 쓰기·활성 전환), embeddings(Voyage·가짜 임베딩 클라이언트). viewer(청크·문서 화면·원문 열람 API), 자리만 있는 패키지: converters. search 앱: 열람 ACL 집합 SQL 한 곳(`acl.py`), 공개 함수(`api.py`), 쌍별 설명 함수(`explain.py`), 하이브리드 후보(`hybrid.py`), 접근 판정 API
db/         PostgreSQL 이미지(pgvector/pgvector:1.0.0-pg17 + pg_bigm v1.2-20261118 소스 빌드)
frontend/   Next.js 앱. DS 토큰은 src/design/tokens.json, 화면은 로그인(/login), 조직 선택(/organizations), 앱 셸(/o/{orgId}/), 문서 관리 탐색기(/o/{orgId}/documents: 폴더 트리, 목록, 폴더 만들기·이름 바꾸기·옮기기·지우기, 새 문서 이름 칸)까지. 로그인 화면의 체험 계정 버튼은 프런트엔드 컨테이너의 KH_DEMO_LOGIN_ENABLED=1일 때만 보이고(백엔드와 같은 값), 브라우저는 같은 오리진 /api/v1/ 세션과 CSRF를 씁니다
compose.yaml, compose.prod.yaml, .github/workflows/ci.yml
deploy/     배포 꾸러미(이슈 19): deploy.sh, smoke.sh, backup.sh, restore.sh, health-check.sh, cleanup-daily.sh, first-seed.sh, ssm-run.sh, lib.sh, check_prod_image.py, aws/deploy-role.yaml(배포 역할 CloudFormation 템플릿), tests/, README.md
.github/workflows/  ci.yml, deploy.yml(수동 배포), backup.yml, cleanup-daily.yml, health-check.yml(매일 정기 실행)
```

- **처리 한도**: 업로드 크기, 구조 상한, 파싱 자식 프로세스 한도, 행 창, 편집기 JSON 상한은 `backend/config/limits.py` 한 곳에 있고 Django 설정으로 노출됩니다. 값은 `backend/tests/test_processing_limits.py`가 고정합니다.
- **PG 확장**: `backend/library/migrations/0001_extensions.py`가 `vector`, `pg_bigm`, `ltree`를 켭니다. pg_bigm이 든 `db/Dockerfile` 이미지에서만 마이그레이션이 통과합니다. 다른 PG 이미지로 바꾸면 안 됩니다.
- **서비스 별칭**: Compose 서비스는 네트워크 별칭 `kh-db`, `kh-backend`, `kh-frontend`를 가집니다. 이후 SmartFlow ERP와 같은 호스트의 앞단 Nginx에 붙을 때 이름이 겹치지 않게 하려는 것입니다.
- **메모리 한도**: 컨테이너에 `mem_limit`을 걸지 않습니다(2026-12-09 결정). 파싱 자식 프로세스의 `RLIMIT_AS`(512 MiB)와 벽시계 제한(60초)만 설정 값으로 둡니다.
- **프런트엔드 테마**: Tailwind 테마는 디자인 시스템 `tokens.json`에서 `npm run theme`으로 `src/app/tokens.css`를 만들어 씁니다. 토큰을 바꾸면 이 명령을 다시 실행해 결과를 함께 커밋해야 하고, 둘이 어긋나면 `npm test`가 실패합니다.
- **`/api/v1/` 프록시**: 프런트엔드(Next.js)가 `/api/v1/`을 백엔드로 넘깁니다. 목적지는 빌드할 때 굳으므로 Docker 이미지는 `BACKEND_INTERNAL_URL` 빌드 인자(기본 `http://kh-backend:8000`)를 씁니다. 로컬에서 `npm run dev`로 띄우면 기본값은 `http://127.0.0.1:8300`입니다.
