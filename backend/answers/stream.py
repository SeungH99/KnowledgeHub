"""질의 SSE와 처리 스레드(시스템 아키텍처 4.1, eng 2회차 D6·D9·Outside #1·#5·#11).

요청 스레드는 `launch`로 처리 스레드를 띄우고 응답 생성기는 큐에서 이벤트를 읽어 쓰기만 한다. 연결이 끊겨 생성기가 닫혀도 처리 스레드는 끝까지
실행해 정산, 응답 커밋, 턴 저장을 마친다(큐는 상한이 없어 쓰는 쪽이 막히지 않는다). 생성기는 heartbeat 주석을 15초마다 보내고 전체 마감을 둔다.
프로세스당 처리 스레드 수는 상한이 있다(`QUERY_PROCESSING_CONCURRENCY`): 자리는 요청 스레드가 스트림 전에 얻고 처리 스레드가 끝나면 돌려준다.
"""

import json
import logging
import queue
import threading
import time
from types import SimpleNamespace

from django.conf import settings

from answers.service import process_query, release_connections
from config.problems import problem_body

logger = logging.getLogger("knowledgehub.answers")

_slots_lock = threading.Lock()
_slots_used = 0


class Slot:
    """얻은 처리 스레드 자리 하나. `release()`는 몇 번 불러도 한 번만 돌려준다(소유자가 여럿이어도 이중 반납이 없다)."""

    def __init__(self, held=True):
        self._lock = threading.Lock()
        self._held = held

    def release(self):
        global _slots_used
        with self._lock:
            held, self._held = self._held, False
        if held:
            with _slots_lock:
                _slots_used = max(0, _slots_used - 1)


def acquire_slot():
    """처리 스레드 자리를 기다리지 않고 얻는다. 가득 차면 None(스트림 전 429 APP_RATE_LIMITED)."""
    global _slots_used
    with _slots_lock:
        if _slots_used >= settings.QUERY_PROCESSING_CONCURRENCY:
            return None
        _slots_used += 1
    return Slot()


def format_event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def launch(job, provider=None):
    """처리 스레드를 띄우고 SSE 바이트를 내는 생성기를 돌려준다. 자리는 `job.slot`(`start_query`가 얻었다)이고 스레드가 끝나거나 시작하지 못하면 돌려준다."""
    events = queue.Queue()
    slot = job.slot if job.slot is not None else Slot(held=False)  # 자리를 얻지 않은 호출(시험)은 쥔 것이 없다

    def emit(name, data):
        if name in ("result", "error"):
            slot.release()  # 클라이언트가 결과를 받자마자 다음 질문을 보내도 자리가 비어 있게 종료 이벤트보다 먼저 돌려준다
        events.put((name, data))

    def run():
        try:
            process_query(job, emit, provider)
        except BaseException:  # noqa: BLE001 - 어떤 경우에도 생성기가 끝나게 한다
            logger.error("질의 처리 스레드가 비정상으로 끝났습니다 request_id=%s", job.request_id)
        finally:
            release_connections()
            slot.release()
            events.put(None)  # 종료 이벤트 없이 끝난 경우를 생성기가 알아챈다

    try:
        threading.Thread(target=run, name="kh-query", daemon=True).start()
    except BaseException:
        slot.release()
        raise
    return _stream(job, events)


def _error_event(job):
    _, body = problem_body(SimpleNamespace(request_id=job.request_id), "INTERNAL_ERROR")
    return format_event("error", {key: body[key] for key in ("code", "request_id", "title", "detail")})


def _stream(job, events):
    yield format_event("turn", {"conversation_id": str(job.conversation_id), "turn_id": str(job.turn_id)})
    deadline = time.monotonic() + settings.QUERY_DEADLINE_SECONDS
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            # 처리 스레드는 계속 돌아 끝까지 저장한다. 화면은 대화를 다시 열어 저장된 턴을 본다.
            yield _error_event(job)
            return
        try:
            item = events.get(timeout=min(settings.QUERY_HEARTBEAT_SECONDS, remaining))
        except queue.Empty:
            yield b": heartbeat\n\n"
            continue
        if item is None:
            yield _error_event(job)
            return
        name, data = item
        yield format_event(name, data)
        if name in ("result", "error"):
            return
