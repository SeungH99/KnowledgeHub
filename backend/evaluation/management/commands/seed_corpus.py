"""가상 새봄유통·한빛유통의 시드 코퍼스(문서 86건)를 올린다(`seed_demo` 다음에 돌린다). 실제 업로드·색인 경로(묶음 등록, 원본 저장, 파일 접수, 파싱 자식 프로세스와 임베딩, 활성 전환)를 지난다.

이미 올라간 문서는 내용이 같으면 건드리지 않아 몇 번 돌려도 같다. 임베딩은 설정의 백엔드(키가 없으면 가짜)이고 이 명령은 외부 호출을 설정이 정한 대로만 한다.
`--keys`로 일부만 올릴 수 있다(시험, 빠른 확인). 한빛유통 문서를 올리는 계정 `seed-hanbit-admin`은 비밀번호가 없어 로그인할 수 없다.
"""

from django.core.management.base import BaseCommand, CommandError

from evaluation import corpus, world
from library.documents.models import Document
from library.embeddings.backend import get_embedder


WAIT_SECONDS = 300  # 다른 워커가 쥔 색인 작업을 기다리는 최대 시간


class Command(BaseCommand):
    help = "Upload the fictional seed corpus through the real upload and index path (run seed_demo first)."

    def add_arguments(self, parser):
        parser.add_argument("--keys", default=None, help="올릴 문서 키(쉼표). 기본은 전부")

    def handle(self, *args, **options):
        try:
            built = world.existing_world()
        except LookupError:
            raise CommandError("Run seed_demo first: the demo organizations do not exist.") from None
        keys = {k for k in options["keys"].split(",") if k} if options["keys"] else None
        unknown = (keys or set()) - {d.key for d in corpus.documents()}
        if unknown:
            raise CommandError(f"알 수 없는 문서 키입니다: {', '.join(sorted(unknown))}")
        before = Document.objects.count()
        try:
            # 워커 서비스가 같은 큐를 가져가므로 이 명령이 끝났을 때 문서가 모두 검색 가능해지도록 다른 워커의 작업도 기다린다(스모크가 바로 질의한다).
            world.load_documents(built, get_embedder(), keys=keys, wait_seconds=WAIT_SECONDS)
        except (world.IndexingFailed, world.IndexingTimeout) as error:
            raise CommandError(f"시드 코퍼스 색인이 끝나지 않았습니다: {error}") from None
        added = Document.objects.count() - before
        wanted = len(keys) if keys else len(corpus.documents())
        if added == 0:
            self.stdout.write(self.style.SUCCESS(f"Seed corpus is already in place ({wanted} documents, nothing changed)."))
        else:
            self.stdout.write(self.style.SUCCESS(f"Seed corpus is ready: {added} documents uploaded and indexed."))
