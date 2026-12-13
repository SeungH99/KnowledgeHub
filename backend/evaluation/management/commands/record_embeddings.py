"""평가용 임베딩을 한 번 녹화한다(이슈 18, 사용자가 진짜 Voyage 키로 실행). 계획의 문서·질의 입력을 공급자에 보내 벡터를 파일 하나로 남긴다.

`--confirm-voyage-calls` 없이는 추정치만 출력하고 아무 호출도 하지 않는다. 키는 환경 변수 `VOYAGE_API_KEY`(.env를 compose가 컨테이너에 넘긴다)에서만 읽고 출력하지 않는다.
`--provider fake`는 키 없이 같은 경로를 확인하는 로컬 증명용이며 결과 파일을 커밋하지 않는다.
"""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from evaluation import dataset, record_plan, recording
from library.embeddings.fake import FakeEmbedder


class Command(BaseCommand):
    help = "Record embeddings for the evaluation (real Voyage calls need --confirm-voyage-calls)."

    def add_arguments(self, parser):
        parser.add_argument("--provider", choices=["voyage", "fake"], default="voyage")
        parser.add_argument("--confirm-voyage-calls", action="store_true", help="이 플래그가 있어야 Voyage API를 부른다")
        parser.add_argument("--output", default=settings.EMBEDDING_RECORDED_FILE)
        parser.add_argument("--sizes", default=",".join(str(s) for s in record_plan.DEFAULT_SIZES), help="비교할 청크 크기(쉼표)")
        parser.add_argument("--dtype", choices=["f32", "f16"], default="f32")

    def handle(self, *args, **options):
        sizes = tuple(int(part) for part in options["sizes"].split(",") if part.strip())
        plan = record_plan.build(dataset.load(), sizes)
        estimate = plan.estimate()
        self.stdout.write(f"청크 크기 {list(plan.sizes)}: 청크 글 {estimate['document_texts']}개, 질의 {estimate['query_texts']}개")
        self.stdout.write(
            f"글자 {estimate['characters']:,}자, 추정 토큰 {estimate['tokens_low']:,}~{estimate['tokens_high']:,} tokens(글자당 0.5~1 토큰 가정), 요청 {estimate['requests']}회(배치)"
        )
        self.stdout.write(f"계획 sha256 {plan.digest()[:16]}")
        if options["provider"] == "fake":
            embedder = FakeEmbedder()
            self.stdout.write("provider=fake: fake vectors for local proof only. 커밋하지 않는다.")
        else:
            if not options["confirm_voyage_calls"]:
                raise CommandError("확인하지 않아 호출하지 않았습니다. 진행하려면 --confirm-voyage-calls 를 붙이세요.")
            try:
                embedder = recording.make_voyage_embedder()
            except ValueError:
                raise CommandError("VOYAGE_API_KEY가 비어 있습니다(.env에 넣고 compose를 다시 올리세요).") from None
            self.stdout.write(f"Voyage 호출을 시작합니다(모델 {embedder.model_key}, 엔드포인트 {settings.EMBEDDING_ENDPOINT}).")
        output = Path(options["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        summary = recording.record(plan, embedder, output, dtype=options["dtype"])
        size = output.stat().st_size
        self.stdout.write(self.style.SUCCESS(f"녹화 완료: {summary['count']}개 벡터, 모델 {summary['model']}, {size:,} bytes -> {output}"))
