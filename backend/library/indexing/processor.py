"""작업 하나의 처리(시스템 아키텍처 5.3 "처리"): 원본 읽기 -> 파싱 자식 프로세스(parse() -> to_html() -> nh3 -> LOCATOR_MISMATCH 검사 -> 청킹)
-> 버전별 정화 HTML 저장(확장 D32) -> 임베딩 -> 청크 쓰기 -> 활성 전환.

호출하는 쪽(워커)이 작업을 이미 임대했다(Claim). 이 함수는 작업을 끝낸 결과를 돌려준다: ACTIVATED, 또는 작업을 닫은 실패 코드, 또는 LEASE_LOST
(임대를 잃어 아무것도 쓰지 않고 멈춤). 예상 밖 예외도 INTERNAL_ERROR로 작업만 닫고 돌려준다(워커가 죽지 않는다). 처리 중 임대는 박동(Heartbeat)이 늘린다.

정화 HTML 파일 키는 `org/{org_id}/html/{version_id}/{job_id}.html`이다. 작업마다 따로 써서, 아직 활성이 아닌 작업이 지금 보이는 활성 버전의 HTML을
덮어쓰지 못하게 한다. 버전의 `html_storage_key`는 활성 전환 트랜잭션이 이 작업의 파일로 옮긴다. PDF는 뷰어가 원본(pdf.js)을 쓰므로 HTML을 저장하지 않는다
(ERD DocumentVersion.html_storage_key). 파서가 낸 원문 오류와 작업 로그는 운영 로그(kh.index)에만 둔다.
"""

import logging

from django.conf import settings

from library.documents import storage
from library.documents.models import Document, DocumentVersion
from library.formats import registry
from library.formats.errors import JobFailure
from library.indexing import chunk_writer, finalize
from library.indexing import queue
from library.indexing.errors import LeaseLost, ShutdownRequested
from library.indexing.heartbeat import Heartbeat
from library.indexing.parse_runner import run_parse

logger = logging.getLogger("kh.index")

PARSER_VERSION = "kh-parse-1"
RELEASED = "RELEASED"  # 종료 요청으로 작업을 큐에 돌려놓았다(임대 반납, 시도 횟수 되돌림)


def _chunk_spec():
    return {"max_chars": settings.CHUNK_MAX_CHARS}


def _html_key(claim):
    return f"org/{claim.org_id}/html/{claim.version_id}/{claim.job_id}.html"


def _precheck(claim):
    """파싱 전에 이미 목표에서 밀렸거나 삭제된 작업이면 그 코드를 돌려준다(헛수고를 줄이는 검사이고 정본은 활성 전환의 검사다)."""
    document = Document.objects.get(pk=claim.document_id)
    if document.deleted_at is not None:
        return finalize.DOCUMENT_DELETED
    if document.target_index_job_id != claim.job_id:
        return finalize.STALE_TARGET
    return None


def _close(claim, code):
    return code if finalize.fail(claim, code) else finalize.LEASE_LOST


def process_job(claim, embedder, *, parse=run_parse, heartbeat=None):
    heartbeat = heartbeat or Heartbeat(claim)
    try:
        return _process(claim, embedder, parse, heartbeat)
    except LeaseLost:
        logger.info("lease lost: job=%s", claim.job_id)
        return finalize.LEASE_LOST
    except ShutdownRequested:
        released = queue.release_lease(claim)
        logger.info("shutdown: job=%s released=%s", claim.job_id, released)
        return RELEASED if released else finalize.LEASE_LOST
    except JobFailure as failure:
        logger.warning("job failed: job=%s code=%s", claim.job_id, failure.code)
        return _close(claim, failure.code)
    except Exception:
        logger.exception("unexpected error: job=%s", claim.job_id)
        return _close(claim, "INTERNAL_ERROR")


def _process(claim, embedder, parse, heartbeat):
    early = _precheck(claim)
    if early is not None:
        return _close(claim, early)

    version = DocumentVersion.objects.get(pk=claim.version_id)
    if not storage.exists(version.storage_key):
        logger.error("original missing: job=%s key=%s", claim.job_id, version.storage_key)
        return _close(claim, "INTERNAL_ERROR")

    output = parse(version.format, storage.local_path(version.storage_key), heartbeat=heartbeat)
    logger.info("parsed: job=%s format=%s blocks=%s chunks=%s vm_hwm_kb=%s seconds=%.2f", claim.job_id, version.format, len(output.blocks), len(output.chunks), output.vm_hwm_kb, output.seconds)
    if version.format == "pdf" and not output.blocks:
        return _close(claim, "PDF_NO_TEXT")

    html_key = None
    if registry.ALL_FORMATS[version.format].viewer != "pdfjs":
        html_key = _html_key(claim)
        storage.put_bytes(html_key, output.html.encode("utf-8"))

    heartbeat()
    vectors = embedder.embed_documents([chunk.text for chunk in output.chunks], heartbeat=heartbeat) if output.chunks else []
    chunk_writer.write_chunks(
        claim, output.chunks, vectors, model_key=embedder.model_key, parser_version=PARSER_VERSION, chunk_spec=_chunk_spec()
    )
    return finalize.activate(claim, html_storage_key=html_key)
