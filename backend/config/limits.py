"""처리 한도(시스템 아키텍처 5.9절, 0단계 측정 기록 2·6절). 모두 설정 값이고 settings.py가 그대로 노출한다.

값의 출처는 2026-12-09 0단계 스파이크 측정과 사용자 결정이다. 임베딩 공급자 확정 뒤 행 창을 다시 잰다(OPEN-22).
컨테이너 mem_limit은 ERP·KH 모두 걸지 않는다(사용자 결정). 여기 있는 메모리 값은 파싱 자식 프로세스의 천장이다.
"""

_MIB = 1024 * 1024

# 업로드 파일 크기 상한(형식 키는 library/formats 레지스트리의 형식 이름과 같다).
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

# 청크 글자 수 상한(PDF·마크다운·텍스트 등 행 창이 아닌 형식). 잠정 값이고 규격은 OPEN-18, 임베딩 공급자와 평가 뒤 이슈 18에서 확정한다.
# 블록 하나가 이보다 길어도 쪼개지 않고 그 블록 하나로 청크를 만든다(블록은 인용 위치의 최소 단위다).
CHUNK_MAX_CHARS = 800

# 편집기 JSON(확장 D66). 검사 순서: 크기, 노드, 표 칸, 깊이, json.loads, 스키마 검증(벽시계 10초).
EDITOR_JSON_MAX_BYTES = 2 * _MIB
EDITOR_JSON_MAX_NODES = 50_000
EDITOR_JSON_MAX_TABLE_CELLS = 10_000
EDITOR_JSON_MAX_DEPTH = 48
EDITOR_VALIDATION_SECONDS = 10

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

# 검색(시스템 아키텍처 3.3, OPEN-04·12·18). 후보 수와 RRF 상수는 잠정이고 검색 평가(이슈 18)에서 확정한다.
SEARCH_KEYWORD_LIMIT = 30  # 키워드 갈래가 RRF에 넘기는 후보 수
SEARCH_VECTOR_LIMIT = 30  # 벡터 갈래(정확 검색)가 RRF에 넘기는 후보 수
SEARCH_RESULT_LIMIT = 20  # 합친 뒤 돌려주는 후보 수
SEARCH_RRF_K = 60  # RRF 상수. 원 논문 관례값(Cormack 외 2009)에서 시작한다
SEARCH_MAX_KEYWORDS = 8  # 질의에서 뽑아 LIKE로 거는 낱말 수 상한(낱말마다 GIN 색인을 한 번 훑는다)
SEARCH_STATEMENT_TIMEOUT_MS = 5_000  # 검색 질의 하나의 DB 시간 상한(SET LOCAL statement_timeout). 넘으면 503 SEARCH_UNAVAILABLE
# 근거 충분성 판정의 벡터 유사도 하한 τ. 평가셋으로 정하는 값이라 이슈 18 전까지 비어 있다(OPEN-15).
EVIDENCE_TAU = None
