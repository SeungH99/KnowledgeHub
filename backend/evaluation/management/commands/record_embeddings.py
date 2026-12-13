"""평가용 임베딩을 한 번 녹화한다(이슈 18, 사용자가 진짜 Voyage 키로 실행). 계획의 문서·질의 입력을 공급자에 보내 벡터를 파일 하나로 남긴다.

`--confirm-voyage-calls` 없이는 추정치만 출력하고 아무 호출도 하지 않는다. 키는 환경 변수 `VOYAGE_API_KEY`(.env를 compose가 컨테이너에 넘긴다)에서만 읽고 출력하지 않는다.
`--provider fake`는 키 없이 같은 경로를 확인하는 로컬 증명용이며 결과 파일을 커밋하지 않는다.
"""

import argparse
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from evaluation import dataset, record_plan, recording
from library.embeddings.fake import FakeEmbedder


def _at_least_one(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("1 이상이어야 합니다")
    return value


def _not_negative(text):
    value = float(text)
    if value < 0:
        raise argparse.ArgumentTypeError("0 이상이어야 합니다")
    return value


class Command(BaseCommand):
    help = "Record embeddings for the evaluation (real Voyage calls need --confirm-voyage-calls)."

    def add_arguments(self, parser):
        parser.add_argument("--provider", choices=["voyage", "fake"], default="voyage")
        parser.add_argument("--confirm-voyage-calls", action="store_true", help="이 플래그가 있어야 Voyage API를 부른다")
        parser.add_argument("--output", default=settings.EMBEDDING_RECORDED_FILE)
        parser.add_argument("--sizes", default=",".join(str(s) for s in record_plan.DEFAULT_SIZES), help="비교할 청크 크기(쉼표)")
        parser.add_argument("--dtype", choices=["f32", "f16"], default="f32")
        pacing = recording.Pacing()
        parser.add_argument("--batch-max-chars", type=_at_least_one, default=pacing.batch_max_chars, help="배치 하나의 입력 글자 수 상한(기본은 작게: 공급자 상한을 모른다)")
        parser.add_argument("--batch-max-texts", type=_at_least_one, default=pacing.batch_max_texts)
        parser.add_argument("--pause-seconds", type=_not_negative, default=pacing.pause_seconds, help="배치 사이 대기(초)")
        parser.add_argument("--rate-limit-wait-seconds", type=_not_negative, default=pacing.rate_limit_wait_seconds, help="HTTP 429면 이만큼 기다렸다 같은 배치를 다시 보낸다(초)")
        parser.add_argument("--max-rate-limit-retries", type=_at_least_one, default=pacing.max_rate_limit_retries, help="429를 기다렸다 다시 보내는 최대 횟수(배치마다)")
        parser.add_argument("--resume", action="store_true", help="앞선 실행이 남긴 부분 파일(출력 경로.partial)의 벡터는 다시 받지 않는다(계획 sha256이 같을 때만)")

    def handle(self, *args, **options):
        sizes = tuple(int(part) for part in options["sizes"].split(",") if part.strip())
        plan = record_plan.build(dataset.load(), sizes)
        estimate = plan.estimate()
        fake = options["provider"] == "fake"
        pacing = recording.Pacing(
            batch_max_chars=options["batch_max_chars"],
            batch_max_texts=options["batch_max_texts"],
            pause_seconds=0 if fake else options["pause_seconds"],  # 가짜 제공자는 대기할 이유가 없다
            rate_limit_wait_seconds=options["rate_limit_wait_seconds"],
            max_rate_limit_retries=options["max_rate_limit_retries"],
        )
        paced = recording.estimate(plan, pacing)
        self.stdout.write(f"청크 크기 {list(plan.sizes)}: 청크 글 {estimate['document_texts']}개, 질의 {estimate['query_texts']}개")
        self.stdout.write(
            f"글자 {estimate['characters']:,}자, 추정 토큰 {estimate['tokens_low']:,}~{estimate['tokens_high']:,} tokens(글자당 0.5~1 토큰 가정)"
        )
        self.stdout.write(
            f"속도 조절: 배치 {paced['batches']}회(배치당 {pacing.batch_max_chars:,}자·{pacing.batch_max_texts}개 이하), 배치 사이 {pacing.pause_seconds:g}초 대기, "
            f"예상 시간 약 {paced['pause_seconds_total'] / 60:.1f}분(대기 합계 {paced['pause_seconds_total']:g}초, 요청 시간과 429 대기는 별도, 429면 {pacing.rate_limit_wait_seconds:g}초 뒤 최대 {pacing.max_rate_limit_retries}번 다시)"
        )
        self.stdout.write(f"계획 sha256 {plan.digest()[:16]}")
        if fake:
            embedder = FakeEmbedder()
            self.stdout.write("provider=fake: fake vectors for local proof only. 커밋하지 않는다.")
        else:
            if not options["confirm_voyage_calls"]:
                raise CommandError("확인하지 않아 호출하지 않았습니다. 진행하려면 --confirm-voyage-calls 를 붙이세요.")
            try:
                embedder = recording.make_voyage_embedder(max_retries=0, batch_max_texts=pacing.batch_max_texts, batch_max_chars=pacing.batch_max_chars)
            except ValueError:
                raise CommandError("VOYAGE_API_KEY가 비어 있습니다(.env에 넣고 compose를 다시 올리세요).") from None
            self.stdout.write(f"Voyage 호출을 시작합니다(모델 {embedder.model_key}, 엔드포인트 {settings.EMBEDDING_ENDPOINT}).")
        output = Path(options["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            summary = recording.record(plan, embedder, output, dtype=options["dtype"], pacing=pacing, progress=self.stdout.write, resume=options["resume"])
        except recording.RecordingFailed as error:
            raise CommandError(str(error)) from None
        size = output.stat().st_size
        self.stdout.write(self.style.SUCCESS(f"녹화 완료: {summary['count']}개 벡터, 모델 {summary['model']}, {size:,} bytes -> {output}"))
