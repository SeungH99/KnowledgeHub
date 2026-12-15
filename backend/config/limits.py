"""처리 한도(시스템 아키텍처 5.9절, 0단계 측정 기록 2·6절). 모두 설정 값이고 settings.py가 그대로 노출한다.

값의 출처는 2026-12-09 0단계 스파이크 측정과 사용자 결정이다. 임베딩 공급자 확정 뒤 행 창을 다시 잰다(OPEN-22).
컨테이너 mem_limit은 ERP·KH 모두 걸지 않는다(사용자 결정). 여기 있는 메모리 값은 파싱 자식 프로세스의 천장이다.
"""

_MIB = 1024 * 1024

# 업로드 파일 크기 상한(형식 키는 library/formats 레지스트리의 형식 이름과 같다).
# 가장 큰 값(25 MiB)을 ERP 저장소의 게이트웨이가 본문 한도에 옮겨 쓴다. 바꾸면 계약 시험(tests/test_edge_contract.py)과 그쪽을 함께 바꾼다.
UPLOAD_MAX_BYTES = {
    "pdf": 25 * _MIB,
    "docx": 10 * _MIB,
    "pptx": 25 * _MIB,
    "xlsx": 10 * _MIB,
    "csv": 25 * _MIB,
    "md": 2 * _MIB,
    "html": 2 * _MIB,
    "txt": 2 * _MIB,
}

# 묶음 등록 상한(OPEN-23 잠정값, 사용자 결정 2026-12-10). 가상 코퍼스와 t3.medium 실측(OPEN-24) 뒤 다시 정한다.
# 묶음 상한은 접수 단계(POST upload-batches/)가 LIMIT_EXCEEDED로 거절한다. 사용자별 동시 색인 작업 수는 워커(이슈 6)가
# 작업 가져오기의 WHERE에서 건다. 값은 여기서 먼저 정해 둔다(시스템 아키텍처 5.3, ERD 4절 "작업 가져오기").
# 묶음 파일 수 상한은 ERP 저장소의 게이트웨이가 옮겨 쓴다. 바꾸면 계약 시험(tests/test_edge_contract.py)과 그쪽을 함께 바꾼다.
UPLOAD_BATCH_MAX_FILES = 50
UPLOAD_BATCH_MAX_BYTES = 200 * _MIB
INDEX_JOBS_PER_USER_CONCURRENT = 2

# 구조 상한. XLSX·CSV는 스트리밍 중 초과하면 중단한다.
PDF_MAX_PAGES = 100
PPTX_MAX_SLIDES = 50
XLSX_MAX_ROWS = 50_000
CSV_MAX_ROWS = 50_000

# OOXML 압축 해제 상한. 열기 전에 ZIP 헤더의 압축 해제 크기로 검사한다.
OOXML_MAX_XML_ENTRY_BYTES = 20 * _MIB
OOXML_MAX_TOTAL_UNCOMPRESSED_BYTES = {"docx": 50 * _MIB, "pptx": 100 * _MIB}
XLSX_MAX_SHEET_XML_BYTES = 100 * _MIB

# 파싱 자식 프로세스. RLIMIT_AS는 파서 import 전에 설정한다.
PARSE_RLIMIT_AS_BYTES = 512 * _MIB
PARSE_WALL_CLOCK_SECONDS = 60
PARSE_CONCURRENCY_PER_WORKER = 1

# Excel·CSV 행 창: 25행 또는 4,000자 중 먼저 닿는 쪽. 창마다 머리 행을 반복한다.
ROW_WINDOW_MAX_ROWS = 25
ROW_WINDOW_MAX_CHARS = 4_000

# 청크 글자 수 상한(PDF·마크다운·텍스트 등 행 창이 아닌 형식). 확정(사용자 확인 2026-12-14, 규격 OPEN-18, 이슈 18 단계 B 실측 뒤).
# 블록 하나가 이보다 길어도 쪼개지 않고 그 블록 하나로 청크를 만든다(블록은 인용 위치의 최소 단위다).
CHUNK_MAX_CHARS = 800

# 편집기 JSON(확장 D66). 검사 순서: 크기, 노드, 표 칸, 깊이, json.loads, 스키마 검증(벽시계 10초).
EDITOR_JSON_MAX_BYTES = 2 * _MIB
EDITOR_JSON_MAX_NODES = 50_000
EDITOR_JSON_MAX_TABLE_CELLS = 10_000
EDITOR_JSON_MAX_DEPTH = 48
EDITOR_VALIDATION_SECONDS = 10

# 편집 임대(확장 D45, 이슈 10). 10분은 설계 값이다. 자동 저장마다, 토큰이 같을 때만 이 값만큼 늘린다. 자동 저장 주기는 편집기 화면 이슈가 이 값보다 훨씬 짧게 정한다.
EDIT_LEASE_SECONDS = 600
# 원문 평문 편집기(마크다운·텍스트·HTML)의 임시 저장 `schema_version`(확장 D66). 값은 이슈 10이 정한 잠정 값이다.
# 서식·표·슬라이드 편집기 JSON은 형식마다 따로 정하고 올린다. 원문 평문 임시 저장·저장의 크기 상한은 min(EDITOR_JSON_MAX_BYTES, 형식별 업로드 상한)이다.
EDITOR_SOURCE_SCHEMA_VERSION = 1

# 임베딩 클라이언트(OPEN-02 사용자 결정 2026-12-10: Voyage AI voyage-4, 1024차원). 시간·재시도 값은 잠정이다(OPEN-12).
# 요청 하나의 최악 시간은 (재시도 + 1) x 요청 시간 상한 + 대기라서 임대 길이보다 훨씬 짧아야 한다(시험이 지킨다).
EMBEDDING_MODEL = "voyage-4"
EMBEDDING_REQUEST_TIMEOUT_SECONDS = 20  # 요청 한 번의 전체 마감 시각(소켓 동작마다가 아니다. 응답을 흘려 보내도 이 시간 뒤에는 끝난다)
EMBEDDING_MAX_RETRIES = 1
EMBEDDING_BATCH_MAX_TEXTS = 128  # 공급자 상한은 요청당 1,000개
# 근거(2026-12-10 확인): voyage-4 글 하나는 문맥 32,000 토큰(Anthropic 임베딩 안내), 요청 하나는 글 1,000개·320K 토큰(Voyage 문서). 한 글자를 한 토큰으로 쳐도 넘지 않는 값이다.
# 글 하나는 임베딩 입력만 이 길이에서 자른다(청크 원문과 키워드 검색은 그대로). 거대한 블록 하나가 요청 한도를 넘어 영영 실패하는 것을 막는다.
EMBEDDING_TEXT_MAX_CHARS = 8_000
EMBEDDING_BATCH_MAX_CHARS = 200_000  # 공급자 상한은 voyage-4 요청당 320K 토큰이라 한 글자를 한 토큰으로 쳐도 넘지 않는 값

# 색인 워커(manage.py run_index_worker, 시스템 아키텍처 5.3, OPEN-07·12). 값은 모두 잠정이고 README에 측정 기록을 남겼다.
INDEX_LEASE_SECONDS = 120  # 가져갈 때와 연장할 때 lease_expires_at = 지금 + 이 값. 파싱 벽시계(60초)보다 길다
INDEX_LEASE_RENEW_SECONDS = 30  # 처리 중 이 간격마다 임대를 연장한다. 임대 길이보다 충분히 짧아야 한다
INDEX_POLL_SECONDS = 2  # 가져갈 작업이 없을 때 다음 폴링까지 기다리는 시간
INDEX_MAX_ATTEMPTS = 3  # 가져가기(attempt)가 이 값에 닿은 작업은 다시 가져가지 않고 WORKER_LOST로 닫는다

# 검색(시스템 아키텍처 3.3, OPEN-04·12·18). 키워드·벡터 후보 수와 RRF 상수는 확정이다(사용자 확인 2026-12-14, 이슈 18 단계 B 실측 뒤). 나머지는 잠정이다.
SEARCH_KEYWORD_LIMIT = 30  # 키워드 갈래가 RRF에 넘기는 후보 수(확정 2026-12-14)
SEARCH_VECTOR_LIMIT = 30  # 벡터 갈래(정확 검색)가 RRF에 넘기는 후보 수(확정 2026-12-14)
SEARCH_RESULT_LIMIT = 20  # 합친 뒤 돌려주는 후보 수
SEARCH_RRF_K = 60  # RRF 상수. 원 논문 관례값(Cormack 외 2009). 확정(2026-12-14)
SEARCH_MAX_KEYWORDS = 8  # 질의에서 뽑아 LIKE로 거는 낱말 수 상한(낱말마다 GIN 색인을 한 번 훑는다)
SEARCH_STATEMENT_TIMEOUT_MS = 5_000  # 검색 질의 하나의 DB 시간 상한(SET LOCAL statement_timeout). 넘으면 503 SEARCH_UNAVAILABLE
# 근거 충분성 판정의 벡터 유사도 하한 τ(OPEN-15). 잠정: 단계 B 2026-12-13 실측(voyage-4 녹화 벡터)에서 답변 가능 최저 0.452(A10), 근거 없음 최고 0.394(N02)라
# 그 사이로 잡았다. 표본이 작다(20건, 10건). 권한 밖 질의는 0.305~0.482라 τ만으로는 다 막지 못하고 ACL이 막는다. 이 값은 voyage-4 기준이다.
# 보정하지 않은 가짜 임베더에는 적용하지 않는다(config/settings.py와 search/sufficiency.py).
EVIDENCE_TAU = 0.42

# 질의 처리와 생성(시스템 아키텍처 4.1·4.2·6·7절, OPEN-05·11·12·14, 이슈 9). 아래 값은 모두 잠정이다. 생성 평가(KH-F08, 질문별 `usage`)로 1회 비용과
# 지연 분포를 잰 뒤 확정한다. T·P는 2026-12-14 후속 질문 재측정으로 확정했다(아래).
GENERATION_MODEL = "claude-sonnet-5-5"  # 2026-12-11 확인: 입력 $2·출력 $10 per MTok, 캐시 읽기 $0.10(문서 Claude Sonnet 5.5 overview)
GENERATION_REQUEST_TIMEOUT_SECONDS = 45  # SDK `timeout`. 요청 한 번(재시도 아님)의 상한. max_tokens 1,500짜리 비스트리밍 요청의 지연보다 충분히 길다
GENERATION_MAX_RETRIES = 1  # SDK `max_retries`. 기본 2회를 쓰지 않는다
GENERATION_RETRY_AFTER_CAP_SECONDS = 10  # SDK는 응답의 retry-after만큼 기다리고 상한은 약 49.7일뿐이다(2.20.0 확인). 응답 헤더 값을 이 값으로 줄여 벽시계를 닫는다
# 호출 하나의 최악 벽시계 = (재시도 + 1) x 요청 상한 + 재시도 대기 상한. gunicorn timeout·graceful_timeout이 이보다 길어야 한다(시험이 지킨다).
GENERATION_WALL_CLOCK_SECONDS = (GENERATION_MAX_RETRIES + 1) * GENERATION_REQUEST_TIMEOUT_SECONDS + GENERATION_MAX_RETRIES * GENERATION_RETRY_AFTER_CAP_SECONDS
GENERATION_MAX_TOKENS = 1_500  # 고정. 지출 예약의 출력 최악값이기도 하다
GENERATION_EFFORT = "medium"  # `output_config.effort`. 확정(2026-12-14, 재측정): between_tools+medium 정답 근거 인용 0.95 = adaptive+medium 0.95, low 0.90, 비용은 같다
# 처리 전체 마감 = 질의 임베딩 최악(요청 상한 x (재시도 + 1) + 대기 10초) + 검색 statement_timeout + 생성 최악 + DB 단계 여유 15초(OPEN-12).
QUERY_DEADLINE_SECONDS = (
    EMBEDDING_REQUEST_TIMEOUT_SECONDS * (EMBEDDING_MAX_RETRIES + 1) + 10
    + SEARCH_STATEMENT_TIMEOUT_MS // 1000
    + GENERATION_WALL_CLOCK_SECONDS
    + 15
)
# ERP 저장소의 게이트웨이가 읽기 시간을 이 값에서 정한다. 바꾸면 계약 시험(tests/test_edge_contract.py)과 그쪽을 함께 바꾼다.
GUNICORN_TIMEOUT_SECONDS = 240  # 질의 처리 마감보다 길어야 한다. graceful_timeout도 같은 값이다(재시작 때 처리 스레드 고아 방지, 아키텍처 8.1)
GUNICORN_THREADS = 8  # 질의 하나가 스레드 2개(요청, 처리)를 쓴다. 동시 질의는 이 값의 절반 정도다. 측정 전 잠정값(OPEN-05)

QUERY_QUESTION_MAX_CHARS = 500  # 질문 길이 한도. 400 INVALID_INPUT
# T·P 확정(사용자 확인 2026-12-14, 이슈 49, OPEN-11). 근거: 후속 질문 재측정(이름표 반영 뒤, T마다 후속 20건) 기계 대용 정확도 T1 0.70, T2 0.75, T3 0.65, T4 0.75, T5 0.65.
# 한 건이 5점이라 추세가 없는 오차 범위이고, 입력 토큰 p50은 T1 6,129, T2 6,459, T3 6,907로 T가 늘수록 늘어난다. T 2는 T 3과 정확도가 같거나 높고 입력이 더 작다.
# P 4 = 2턴 x 2청크: 평가의 이전 턴은 청크를 하나씩만 인용해 도구가 제안한 P 2는 여러 청크를 인용한 턴으로는 재지 못했다.
QUERY_PRIOR_TURNS = 2  # T: 모델 맥락에 넣을 이전 턴 수(확정 2026-12-14)
QUERY_PRIOR_CHUNKS = 4  # P: 모델에 다시 보낼 이전 청크 수(확정 2026-12-14)
QUERY_NEW_CANDIDATES = 8  # N: RRF 상위에서 새로 보내는 후보 수(후보 전체 SEARCH_RESULT_LIMIT 중)
QUERY_EVIDENCE_MAX = 5  # 근거 전용 결과에 싣는 근거 수
QUERY_PROCESSING_CONCURRENCY = 4  # 프로세스당 처리 스레드 세마포어. 넘으면 스트림 전 429 APP_RATE_LIMITED(OPEN-05, 측정 전 잠정값)
QUERY_HEARTBEAT_SECONDS = 15  # SSE 주석 heartbeat 간격(아키텍처 4.1)
QUERY_IN_PROGRESS_EXPIRY_SECONDS = QUERY_DEADLINE_SECONDS + 60  # 진행 중 표시의 만료. 죽은 프로세스의 행은 이 시각 뒤 회수된다(아키텍처 8.1)

# 지출(아키텍처 6절, ERD 2.3). 금액은 마이크로 달러(1 USD = 1,000,000)의 정수다.
GENERATION_PRICE_MICRO_USD_PER_MTOK = {"input": 2_000_000, "output": 10_000_000, "cache_read": 100_000, "cache_write": 2_500_000}
# 정산 규칙: `usage`가 있으면 그 값, 없으면 호출의 모든 시도가 깨끗한 거절(429와 408·409를 뺀 4xx)일 때만 0이고 그 밖의 실패는 예약액 전부다(answers/service.py `_actual_cost`).
GENERATION_TOKENS_PER_CHAR_UPPER = 2  # 지출 예약의 입력 토큰 상한 = 글자 수 x 이 값(한 글자를 두 토큰으로 쳐도 넘지 않는 값, 측정 전 잠정값)
GENERATION_PROMPT_OVERHEAD_TOKENS = 100  # search_result 블록·text 블록마다 더하는 구조 토큰(잠정)
GENERATION_DAILY_CAP_MICRO_USD = 1_300_000  # 일일 지출 상한 $1.30(2026-12-14 사용자 확인). 가정: 예산 $100 - 다른 몫(개발·평가·임베딩) $20 = $80을 공개 60일로 나눈 하루 약 $1.33. 호출 비용은 2026-12-14 재측정 p50 $0.0124, p95 $0.0170, 최대 $0.0220
SPEND_RESERVATION_EXPIRY_SECONDS = QUERY_DEADLINE_SECONDS + 60  # 이 시간이 지난 예약은 정리 명령이 회수한다(아키텍처 6절 "만료 기준 TBD")

# 공개 시연 상한(D8, D13, D23).
DEMO_SESSION_GENERATION_LIMIT = 7  # 방문 세션당 생성 호출 수(2026-12-14 사용자 확인). 하루 10세션 x 7회 x p95 $0.0170 = $1.19로 일일 상한 $1.30 안이다
DEMO_MAX_CONCURRENT_GENERATIONS = 3  # 시연 전체 동시 생성 N건(IP당 1건과 별개, 값 측정 뒤)
# ERP 저장소의 게이트웨이가 자기 429의 Retry-After에 같은 값을 옮겨 쓴다. 바꾸면 계약 시험(tests/test_edge_contract.py)과 그쪽을 함께 바꾼다.
QUERY_RETRY_AFTER_SECONDS = 10  # 429 GENERATION_IN_PROGRESS·APP_RATE_LIMITED의 Retry-After 헤더(초, 잠정값)

# 매일 정리 명령(manage.py cleanup_daily, 시스템 아키텍처 8.1, 이슈 11). 만료 기준은 문서가 정한 값(D16·D21·확장 D26·D31·D58)과 이 이슈가 정한 잠정 값으로 나뉜다.
# 정리는 데이터를 지우므로 기준 값을 줄이는 것은 사용자 확인 뒤에 한다. 시험은 기준의 안쪽과 바깥쪽(23시간 대 25시간, 29일 대 31일)을 과거로 돌린 행으로 확인한다.
CLEANUP_DEMO_VISIT_IDLE_HOURS = 24  # D16: 마지막 활동 뒤 이 시간이 지나고 진행 중 표시가 없는 시연 방문을 방문 행째 지운다(대화·턴은 연쇄 삭제)
CLEANUP_REVOKED_CONVERSATION_DAYS = 30  # D11·D21: 멤버십 철회(revoked_at) 뒤 이 기간이 지난 (조직, 사용자)의 대화·턴을 지운다
CLEANUP_DRAFT_DOCUMENT_DAYS = 30  # 확장 D26: 저장·자동 저장이 이 기간 없는 저장 전(DRAFT) 문서(버전 없음)를 지운다
CLEANUP_CONFLICT_COPY_DAYS = 30  # 확장 D58: 만든 시각부터 이 기간이 지난 충돌 사본을 지운다
CLEANUP_UPLOAD_PENDING_HOURS = 24  # 확장 D31: 이 시간 안에 안 올라온 파일 대기(UPLOAD_PENDING) 문서를 지운다
# 아래 셋은 문서가 값을 정하지 않아 이 이슈가 정한 잠정 값이다(사용자 확인 전).
CLEANUP_BATCH_SIZE = 200  # 한 번에 고르고 지우는 행 수. 트랜잭션 하나가 오래 잠금을 쥐지 않게 끊는다
CLEANUP_SOFT_DELETED_DOCUMENT_GRACE_HOURS = 24  # 소프트 삭제 문서를 물리 정리하기 전 유예. 이미 문서를 읽은 질의·색인 작업이 끝날 시간을 준다
CLEANUP_ORPHAN_ORIGINAL_MIN_AGE_HOURS = 24  # 참조 없는 원본 파일을 지우기 전 최소 나이(수정 시각). 파일을 쓴 뒤 행이 커밋되기 전의 파일을 지우지 않는다
# 멱등 기록 보존(시스템 아키텍처·ERD·API 명세서가 "TBD"로 둔 값, 이슈 10이 이 이슈로 미뤘다). 응답 유실 뒤 재시도는 분 단위라 24시간이면 충분하지만 여유를 둔다.
IDEMPOTENCY_RECORD_RETENTION_DAYS = 7
