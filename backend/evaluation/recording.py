"""녹화 실행(이슈 18). 계획의 모든 입력을 임베더로 보내 벡터를 녹화 파일(`library/embeddings/recorded.py` 형식)로 쓴다.

진짜 호출은 `make_voyage_embedder()`가 만든 `VoyageEmbedder` 하나뿐이고 명령이 확인 플래그를 받은 뒤에만 부른다. 키는 설정에서만 읽고 어디에도 쓰거나 출력하지 않는다.

속도 조절(`Pacing`): 배치를 작게 나눠 한 번에 한 배치씩 보내고 배치 사이를 쉬며, 429면 기다렸다 같은 배치를 다시 보낸다. 운영 `VoyageEmbedder`의 기본 동작(재시도 1회, 백오프 1초)은
그대로 두고 이 경로에서만 쓴다(녹화는 재시도를 이 모듈이 맡도록 `max_retries=0`으로 만든다). 첫 실행이 HTTP 429로 실패한 뒤 넣었다(사용자 실행, 2026-12-13).
기본값의 근거: Voyage 문서(https://docs.voyageai.com/docs/rate-limits, 2026-12-13 확인)는 사용 등급 1(결제 수단 등록) 계정의 voyage-4 기본 상한을 분당 8M 토큰·2,000 요청으로 적는다. 결제 수단이 없는
계정의 상한은 이 문서에 없어 **미확인**이다. 429를 받은 계정의 상한을 알 수 없으므로 기본값은 보수적으로 잡았다(배치 8,000자, 배치 사이 21초, 429면 60초 뒤 최대 5번 다시). 상한을 확인하면 옵션으로 올린다.

진행을 잃지 않는다: 배치마다 받은 벡터를 부분 파일(`출력 경로.partial`, 완성 파일과 같은 형식에 계획 sha256을 머리글에 적고 늘 float32)에 쓰고, 실패하면 거기까지를 남긴다.
`resume=True`면 계획 sha256과 모델이 같은 부분 파일의 벡터는 다시 보내지 않는다. 끝나면 부분 파일을 지운다.
"""

import datetime
import time
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from library.embeddings import recorded
from library.embeddings.errors import EmbeddingFailed
from library.embeddings.voyage import VoyageEmbedder


@dataclass(frozen=True)
class Pacing:
    batch_max_chars: int = 8_000  # 배치 하나의 입력 글자 수 상한(임베딩 입력 상한에서 자른 길이로 센다). 공급자 상한은 미확인이라 작게 둔다
    batch_max_texts: int = 128
    pause_seconds: float = 21  # 배치 사이 대기. 분당 3요청 안팎으로 맞춘 값이고 근거는 위 설명(미확인 상한에 대한 가정)이다
    rate_limit_wait_seconds: float = 60  # 429면 이만큼 기다렸다 같은 배치를 다시 보낸다(분당 상한이 풀리는 데 걸리는 시간 가정)
    max_rate_limit_retries: int = 5


class RecordingFailed(Exception):
    """녹화가 중간에 멈췄다. 메시지에 이유(공급자 설명 포함)와 이어서 하는 방법을 담는다. 키는 담지 않는다."""


sleep = time.sleep  # 시험이 바꿔 끼운다(record의 sleep 인자가 우선)


def make_voyage_embedder(max_retries=None, batch_max_texts=None, batch_max_chars=None):
    """설정의 키·엔드포인트·모델로 Voyage 클라이언트를 만든다. 키가 없으면 ValueError(키 값은 담지 않는다).

    녹화는 max_retries=0과 작은 배치로 부른다(재시도와 속도 조절을 `record`가 맡는다). 운영 설정 값은 그대로다.
    """
    if not settings.VOYAGE_API_KEY:
        raise ValueError("VOYAGE_API_KEY가 비어 있습니다.")
    return VoyageEmbedder(
        api_key=settings.VOYAGE_API_KEY,
        endpoint=settings.EMBEDDING_ENDPOINT,
        model=settings.EMBEDDING_MODEL,
        timeout=settings.EMBEDDING_REQUEST_TIMEOUT_SECONDS,
        max_retries=settings.EMBEDDING_MAX_RETRIES if max_retries is None else max_retries,
        batch_max_texts=batch_max_texts or settings.EMBEDDING_BATCH_MAX_TEXTS,
        batch_max_chars=batch_max_chars or settings.EMBEDDING_BATCH_MAX_CHARS,
        text_max_chars=settings.EMBEDDING_TEXT_MAX_CHARS,
    )


def partial_path(output):
    return Path(str(output) + ".partial")


def batches(texts, pacing, text_max_chars=None):
    """texts를 배치 글자 수·글 수 상한 안으로 순서대로 묶는다. 글 하나가 상한보다 길면 혼자 한 배치다(글은 임베딩 입력 상한에서 자른 길이로 센다)."""
    limit = text_max_chars or settings.EMBEDDING_TEXT_MAX_CHARS
    result, current, chars = [], [], 0
    for text in texts:
        size = min(len(text), limit)
        if current and (len(current) >= pacing.batch_max_texts or chars + size > pacing.batch_max_chars):
            result.append(current)
            current, chars = [], 0
        current.append(text)
        chars += size
    if current:
        result.append(current)
    return result


def estimate(plan, pacing):
    """배치 수와 배치 사이 대기 시간 합(초). 요청 자체의 시간과 429 대기는 따로다."""
    count = len(batches(plan.documents, pacing)) + len(batches(plan.queries, pacing))
    return {"batches": count, "pause_seconds_total": max(0, count - 1) * pacing.pause_seconds}


def _embed_queries(embedder, texts):
    batch = getattr(embedder, "embed_queries", None)
    return batch(texts) if batch is not None else [embedder.embed_query(text) for text in texts]


def _load_partial(path, plan, model, say):
    """같은 계획·모델의 부분 파일이면 그 벡터를 읽는다. 아니면 None(그 사실을 알린다)."""
    if not path.exists():
        return None
    try:
        partial = recorded.RecordedEmbedder.load(path)
    except recorded.RecordedFileError:
        say("부분 파일을 읽을 수 없어 쓰지 않고 처음부터 받습니다.")
        return None
    if partial.header.get("plan_sha256") != plan.digest() or partial.model_key != model:
        say("부분 파일의 계획(sha256)이나 모델이 지금과 달라 부분 파일을 쓰지 않고 처음부터 받습니다.")
        return None
    return partial


def _describe(error):
    detail = getattr(error, "provider_detail", None)
    return f"{error}" + (f" 공급자 설명: {detail}" if detail else "")


def record(plan, embedder, output, *, dtype="f32", recorded_at=None, pacing=None, sleep=None, progress=None, resume=False):
    """계획의 문서·질의 입력을 모두 임베딩해 output에 쓴다. 요약 {model, count, path, dtype}를 돌려준다.

    pacing이 None이면 임베더에 한 번에 보낸다(가짜 임베더·시험용). 주면 배치마다 보내고 쉬며 429를 기다리고 부분 파일을 남긴다(위 설명).
    """
    stamp = recorded_at or datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if pacing is None:
        documents = embedder.embed_documents(plan.documents)
        queries = _embed_queries(embedder, plan.queries)
        entries = [("document", text, vector) for text, vector in zip(plan.documents, documents, strict=True)]
        entries += [("query", text, vector) for text, vector in zip(plan.queries, queries, strict=True)]
        recorded.write_file(output, model=embedder.model_key, entries=entries, recorded_at=stamp, dtype=dtype)
        return {"model": embedder.model_key, "count": len(entries), "path": str(output), "dtype": dtype}

    sleeper_ = sleep or globals()["sleep"]

    def sleeper(seconds):
        if seconds > 0:  # 0초는 기다리지 않는다(가짜 제공자, 시험)
            sleeper_(seconds)

    say = progress or (lambda line: None)
    part = partial_path(output)
    done = {}  # (input_type, 글) -> 벡터
    if resume:
        partial = _load_partial(part, plan, embedder.model_key, say)
        if partial is not None:
            for kind, text in plan.inputs():
                if not partial.missing([(kind, text)]):
                    done[kind, text] = partial.embed_documents([text])[0] if kind == "document" else partial.embed_query(text)
            say(f"부분 파일에서 {len(done)}개를 이어받았습니다.")

    def save_partial():
        entries = [(kind, text, vector) for (kind, text), vector in done.items()]
        recorded.write_file(part, model=embedder.model_key, entries=entries, recorded_at=stamp, dtype="f32", extra={"plan_sha256": plan.digest()})

    pending = [(kind, batch) for kind, texts in (("document", plan.documents), ("query", plan.queries))
               for batch in batches([t for t in texts if (kind, t) not in done], pacing)]
    total_chars = sum(len(recorded.embedding_input(t)) for _, batch in pending for t in batch)
    sent_chars = 0
    for number, (kind, batch) in enumerate(pending, start=1):
        if number > 1:
            sleeper(pacing.pause_seconds)
        attempt = 0
        while True:
            try:
                vectors = embedder.embed_documents(batch) if kind == "document" else _embed_queries(embedder, batch)
                break
            except EmbeddingFailed as error:
                if error.status_code == 429 and attempt < pacing.max_rate_limit_retries:
                    attempt += 1
                    say(f"HTTP 429: {pacing.rate_limit_wait_seconds:g}초 기다린 뒤 같은 배치를 다시 보냅니다({attempt}/{pacing.max_rate_limit_retries}). {_describe(error)}")
                    sleeper(pacing.rate_limit_wait_seconds)
                    continue
                raise RecordingFailed(
                    f"{kind} 배치 {number}/{len(pending)}에서 멈췄습니다. {_describe(error)} "
                    f"받은 {len(done)}개는 {part}에 남겼습니다. 같은 명령에 --resume을 붙여 이어서 받으세요."
                ) from None
        for text, vector in zip(batch, vectors, strict=True):
            done[kind, text] = vector
        save_partial()
        sent_chars += sum(len(recorded.embedding_input(t)) for t in batch)
        say(f"[{number}/{len(pending)}] {kind} {len(batch)}개 {sum(len(recorded.embedding_input(t)) for t in batch):,}자 (누적 {sent_chars:,}/{total_chars:,}자)")

    entries = [(kind, text, done[kind, text]) for kind, text in plan.inputs()]
    recorded.write_file(output, model=embedder.model_key, entries=entries, recorded_at=stamp, dtype=dtype)
    part.unlink(missing_ok=True)
    return {"model": embedder.model_key, "count": len(entries), "path": str(output), "dtype": dtype}
