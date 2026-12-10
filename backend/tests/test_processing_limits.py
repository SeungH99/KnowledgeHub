"""처리 한도 값 시험. 정본은 시스템 아키텍처 5.9절과 0단계 측정 기록 2·6절이다."""

from django.conf import settings

MIB = 1024 * 1024


def test_upload_size_caps_per_format():
    assert settings.UPLOAD_MAX_BYTES == {
        "pdf": 25 * MIB,
        "docx": 10 * MIB,
        "pptx": 25 * MIB,
        "xlsx": 10 * MIB,
        "csv": 25 * MIB,
        "md": 2 * MIB,
        "html": 2 * MIB,
        "txt": 2 * MIB,
    }


def test_upload_size_caps_cover_the_eight_registered_formats():
    assert sorted(settings.UPLOAD_MAX_BYTES) == ["csv", "docx", "html", "md", "pdf", "pptx", "txt", "xlsx"]


def test_structure_caps():
    assert settings.PDF_MAX_PAGES == 100
    assert settings.PPTX_MAX_SLIDES == 50
    assert settings.XLSX_MAX_ROWS == 50_000
    assert settings.CSV_MAX_ROWS == 50_000


def test_ooxml_decompression_caps():
    assert settings.OOXML_MAX_XML_ENTRY_BYTES == 20 * MIB
    assert settings.OOXML_MAX_TOTAL_UNCOMPRESSED_BYTES == {"docx": 50 * MIB, "pptx": 100 * MIB}
    assert settings.XLSX_MAX_SHEET_XML_BYTES == 100 * MIB


def test_parse_process_limits():
    assert settings.PARSE_RLIMIT_AS_BYTES == 512 * MIB
    assert settings.PARSE_WALL_CLOCK_SECONDS == 60
    assert settings.PARSE_CONCURRENCY_PER_WORKER == 1


def test_row_window_for_excel_and_csv():
    assert settings.ROW_WINDOW_MAX_ROWS == 25
    assert settings.ROW_WINDOW_MAX_CHARS == 4_000


def test_editor_json_caps():
    assert settings.EDITOR_JSON_MAX_BYTES == 2 * MIB
    assert settings.EDITOR_JSON_MAX_NODES == 50_000
    assert settings.EDITOR_JSON_MAX_TABLE_CELLS == 10_000
    assert settings.EDITOR_JSON_MAX_DEPTH == 48
    assert settings.EDITOR_VALIDATION_SECONDS == 10


def test_no_container_memory_limit_is_a_django_setting():
    # mem_limit은 ERP·KH 모두 걸지 않는다(2026-12-09 사용자 결정). 파싱 자식의 RLIMIT_AS만 있다.
    assert not hasattr(settings, "CONTAINER_MEM_LIMIT")


def test_upload_batch_limits_are_the_open_23_provisional_values():
    # 사용자 결정 2026-12-10: 묶음당 파일 50개, 묶음 전체 200 MiB, 사용자별 동시 색인 작업 2건(잠정, OPEN-24 실측 뒤 재확정).
    assert settings.UPLOAD_BATCH_MAX_FILES == 50
    assert settings.UPLOAD_BATCH_MAX_BYTES == 200 * MIB
    assert settings.INDEX_JOBS_PER_USER_CONCURRENT == 2
