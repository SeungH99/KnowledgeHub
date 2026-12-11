"""질의 SSE 생성기와 처리 스레드 자리(시스템 아키텍처 4.1, Outside #1·#5). 스레드와 큐만 보는 단위 시험이라 DB가 필요 없다."""

import json
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from answers import stream


@pytest.fixture(autouse=True)
def fresh_slots(settings):
    settings.QUERY_PROCESSING_CONCURRENCY = 2
    stream._slots_used = 0
    yield
    stream._slots_used = 0


def make_job():
    return SimpleNamespace(conversation_id=uuid4(), turn_id=uuid4(), request_id="req-stream-test", slot=stream.acquire_slot())


def parse(chunks):
    events = []
    for chunk in chunks:
        text = chunk.decode()
        if text.startswith(":"):
            events.append(("heartbeat", None))
            continue
        name, data = text.strip().split("\n")
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


def test_slots_are_limited_per_process_and_returned_when_released():
    first, second = stream.acquire_slot(), stream.acquire_slot()
    assert first and second
    assert stream.acquire_slot() is None

    first.release()

    assert stream.acquire_slot()


def test_a_slot_is_returned_only_once_however_often_it_is_released():
    mine, other = stream.acquire_slot(), stream.acquire_slot()

    mine.release()
    mine.release()
    mine.release()

    assert stream._slots_used == 1  # 다른 쪽 자리는 그대로다
    other.release()
    assert stream._slots_used == 0


def test_the_slot_is_free_by_the_time_the_terminal_event_is_emitted(monkeypatch):
    # 클라이언트가 결과를 받자마자 다음 질문을 보내도 자리가 비어 있어야 한다(스레드가 끝나기를 기다리지 않는다).
    seen = {}

    def fake_process(job, emit, provider=None):
        emit("result", {"status": "answered"})
        seen["used_right_after_emit"] = stream._slots_used

    monkeypatch.setattr(stream, "process_query", fake_process)
    events = parse(stream.launch(make_job()))

    assert [name for name, _ in events] == ["turn", "result"]
    assert seen == {"used_right_after_emit": 0}


def test_a_thread_that_dies_without_a_terminal_event_ends_the_stream_with_one_internal_error(monkeypatch):
    def broken(job, emit, provider=None):
        raise SystemExit("처리 스레드가 비정상 종료")

    monkeypatch.setattr(stream, "process_query", broken)
    events = parse(stream.launch(make_job()))

    assert [name for name, _ in events] == ["turn", "error"]
    assert events[-1][1]["code"] == "INTERNAL_ERROR" and events[-1][1]["request_id"] == "req-stream-test"
    assert stream._slots_used == 0


def test_idle_periods_send_heartbeat_comments_and_the_deadline_ends_the_stream(settings, monkeypatch):
    settings.QUERY_HEARTBEAT_SECONDS = 0.05
    settings.QUERY_DEADLINE_SECONDS = 0.3
    release = threading.Event()
    monkeypatch.setattr(stream, "process_query", lambda job, emit, provider=None: release.wait(5))
    started = time.monotonic()
    events = parse(stream.launch(make_job()))
    elapsed = time.monotonic() - started
    release.set()

    names = [name for name, _ in events]
    assert names[0] == "turn" and names.count("heartbeat") >= 2 and names[-1] == "error"
    assert events[-1][1]["code"] == "INTERNAL_ERROR"
    assert elapsed < 2


def test_the_stream_ends_after_the_first_terminal_event_and_ignores_the_rest(monkeypatch):
    def noisy(job, emit, provider=None):
        emit("stage", {"stage": "searching", "label": "근거 검색"})
        emit("result", {"status": "answered"})
        emit("stage", {"stage": "late"})

    monkeypatch.setattr(stream, "process_query", noisy)
    events = parse(stream.launch(make_job()))

    assert [name for name, _ in events] == ["turn", "stage", "result"]


def test_event_lines_are_utf8_json_without_escaped_korean():
    assert stream.format_event("stage", {"label": "근거 검색"}) == 'event: stage\ndata: {"label": "근거 검색"}\n\n'.encode()
