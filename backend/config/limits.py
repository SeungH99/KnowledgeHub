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
