"""합성 가상 코퍼스로 pg_bigm 2음절 EXPLAIN과 검색 p95를 잰다(OPEN-03·04). 개발·측정 도구이고 쓴 행은 마지막에 되돌려 남기지 않는다.

한 트랜잭션 안에서 가상 조직·사용자·문서·청크(한글 낱말 조합)·임베딩(무작위 단위 벡터)을 만들고 ANALYZE한 뒤 `search.candidates`를 질의 수만큼 불러
시간을 잰다. 임베딩 호출은 가짜 임베더라 네트워크 시간은 들어 있지 않다(실제 Voyage 지연은 별도, 이슈 6 기록). 벡터는 정확 검색(색인 없음)이다.
문서의 70%는 조직 공개, 20%는 사용자의 부서, 10%는 다른 부서(ACL이 걸러야 하는 문서)다.
"""

import math
import random
import statistics
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from library.documents.models import Document, DocumentVersion, IndexJob
from library.embeddings.fake import FakeEmbedder
from library.folders.models import Folder
from organizations.models import Department, DepartmentMembership, Membership, Organization, Role, User
from search import acl
from search.api import candidates
from search.scope import AccessScope

WORDS = (
    "구매 승인 한도 출장 정산 영수증 결재 품의 견적 발주 검수 입고 재고 반품 환불 계약 거래 협력 업체 평가 "
    "보안 접근 권한 문서 보관 폐기 교육 휴가 근태 복지 급여 경비 예산 감사 위험 점검 사고 보고 회의 안건"
).split()
CHUNKS_PER_DOCUMENT = 20
QUERIES = ("구매", "승인 한도", "출장 정산 영수증", "견적 발주 검수", "보안 접근 권한 문서", "환불", "계약 협력 업체", "감사 보고")


class _Rollback(Exception):
    pass


def _unit_vector(rng):
    values = [rng.gauss(0, 1) for _ in range(1024)]
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values]


def _percentile(sorted_values, fraction):
    index = min(len(sorted_values) - 1, math.ceil(fraction * len(sorted_values)) - 1)
    return sorted_values[index]


class Command(BaseCommand):
    help = "Measure the pg_bigm 2-syllable plan and hybrid search latency on a synthetic fictional corpus (rolled back)."

    def add_arguments(self, parser):
        parser.add_argument("--chunks", type=int, default=20000, help="synthetic chunk count")
        parser.add_argument("--queries", type=int, default=200, help="timed candidates() calls")
        parser.add_argument("--seed", type=int, default=7)

    def handle(self, *args, **options):
        chunks, queries = options["chunks"], options["queries"]
        if chunks < CHUNKS_PER_DOCUMENT or queries < 1:
            raise CommandError(f"chunks must be >= {CHUNKS_PER_DOCUMENT} and queries must be >= 1")
        try:
            with transaction.atomic():
                self._measure(chunks, queries, options["seed"])
                raise _Rollback
        except _Rollback:
            self.stdout.write("rolled back: no rows were kept")

    def _explain(self, sql, params=()):
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)
            return "\n".join(row[0] for row in cursor.fetchall())

    def _measure(self, chunks, queries, seed):
        rng = random.Random(seed)
        org = Organization.objects.create(name="측정용 가상 조직")
        mine, other = Department.objects.create(org=org, name="구매팀"), Department.objects.create(org=org, name="영업팀")
        user = User.objects.create_user(username=f"measure-{seed}", password=None)
        Membership.objects.create(org=org, user=user, role=Role.MEMBER)
        DepartmentMembership.objects.create(org=org, department=mine, user=user)
        self._load(org, user, mine, other, chunks, rng)
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE library_chunk")
            cursor.execute("ANALYZE library_chunkembedding")
            cursor.execute("ANALYZE library_document")

        scope = AccessScope(org_id=org.id, user_id=user.id)
        embedder = FakeEmbedder()
        timings = []
        for index in range(queries):
            started = time.perf_counter()
            candidates(scope, QUERIES[index % len(QUERIES)], embedder=embedder)
            timings.append((time.perf_counter() - started) * 1000)
        timings.sort()

        self.stdout.write(f"chunks: {chunks}  documents: {chunks // CHUNKS_PER_DOCUMENT}  queries: {queries}")
        self.stdout.write("== 2음절 LIKE 계획(기본 플래너) ==")
        self.stdout.write(self._explain("SELECT id FROM library_chunk WHERE text LIKE %s", ["%구매%"]))
        self.stdout.write("== 2음절 LIKE 계획(enable_seqscan=off, 색인을 쓸 수 있는지) ==")
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_seqscan = off")
        self.stdout.write(self._explain("SELECT id FROM library_chunk WHERE text LIKE %s", ["%구매%"]))
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL enable_seqscan = on")
        self.stdout.write("== 키워드 갈래(ACL 조인 포함) ==")
        self.stdout.write(self._keyword_plan(scope))
        self.stdout.write("== 벡터 갈래(ACL 조인 + 정확 검색) ==")
        self.stdout.write(self._vector_plan(scope, embedder))
        self.stdout.write(
            "latency ms: p50 {:.1f}  p95 {:.1f}  max {:.1f}  mean {:.1f}".format(
                _percentile(timings, 0.5), _percentile(timings, 0.95), timings[-1], statistics.fmean(timings)
            )
        )

    def _keyword_plan(self, scope):
        source, params = acl.active_chunks_from(scope)
        sql = f"SELECT c.id {source} WHERE c.text LIKE %s ORDER BY bigm_similarity(c.text, %s) DESC, c.id LIMIT 30"
        return self._explain(sql, [*params, "%구매%", "구매 승인"])

    def _vector_plan(self, scope, embedder):
        source, params = acl.active_chunks_from(scope)
        literal = "[" + ",".join(repr(float(v)) for v in embedder.embed_query("구매 승인 한도")) + "]"
        sql = (
            f"SELECT c.id {source} JOIN library_chunkembedding e ON e.chunk_id = c.id AND e.model_key = %s "
            "ORDER BY e.embedding <=> %s::vector, c.id LIMIT 30"
        )
        return self._explain(sql, [*params, embedder.model_key, literal])

    def _load(self, org, user, mine, other, chunks, rng):
        root = Folder.objects.get(org=org, parent__isnull=True)
        document_count = chunks // CHUNKS_PER_DOCUMENT
        documents = []
        for index in range(document_count):
            roll = index % 10
            visibility = "ORG" if roll < 7 else "DEPARTMENTS"
            documents.append(
                Document(org=org, folder=root, title=f"가상 문서 {index}.md", format="md", lifecycle="READY", visibility=visibility, created_by_user=user)
            )
        Document.objects.bulk_create(documents)
        for index, document in enumerate(documents):
            if document.visibility == "DEPARTMENTS":
                department = mine if index % 10 < 9 else other
                document.documentdepartment_set.create(org=org, department=department)
        versions = [
            DocumentVersion(
                org=org, document=document, version_no=1, format="md", source="UPLOAD", status="ACTIVE", storage_key=f"measure/{document.id}",
                sha256="0" * 64, byte_size=1, uploaded_by_user=user, activated_at=timezone.now(),
            )
            for document in documents
        ]
        DocumentVersion.objects.bulk_create(versions)
        jobs = [
            IndexJob(org=org, document=version.document, version=version, kind="INITIAL", status="READY", requested_by_user=user, finished_at=timezone.now())
            for version in versions
        ]
        IndexJob.objects.bulk_create(jobs)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE library_document d SET active_version_id = j.version_id, active_index_job_id = j.id, target_index_job_id = j.id
                FROM library_indexjob j WHERE j.document_id = d.id AND d.org_id = %s
                """,
                [org.id],
            )
            cursor.execute("CREATE TEMP TABLE measure_words (i int, w text) ON COMMIT DROP")
            cursor.executemany("INSERT INTO measure_words VALUES (%s, %s)", list(enumerate(WORDS)))
            cursor.execute(
                """
                INSERT INTO library_chunk (id, org_id, document_id, version_id, index_job_id, ordinal, text)
                SELECT gen_random_uuid(), j.org_id, j.document_id, j.version_id, j.id, g.n,
                       (SELECT string_agg(w.w, ' ') FROM measure_words w
                        WHERE w.i IN (SELECT (abs(hashtext(j.id::text || g.n::text || k::text)) %% %s) FROM generate_series(1, 10) k))
                FROM library_indexjob j CROSS JOIN generate_series(0, %s) AS g(n) WHERE j.org_id = %s
                """,
                [len(WORDS), CHUNKS_PER_DOCUMENT - 1, org.id],
            )
            pool = [_unit_vector(rng) for _ in range(64)]
            cursor.execute("CREATE TEMP TABLE measure_pool (i int, v vector(1024)) ON COMMIT DROP")
            cursor.executemany(
                "INSERT INTO measure_pool VALUES (%s, %s::vector)", [(i, "[" + ",".join(repr(x) for x in v) + "]") for i, v in enumerate(pool)]
            )
            cursor.execute(
                """
                INSERT INTO library_chunkembedding (org_id, chunk_id, model_key, embedding)
                SELECT c.org_id, c.id, %s, p.v FROM library_chunk c JOIN measure_pool p ON p.i = (abs(hashtext(c.id::text)) %% 64)
                WHERE c.org_id = %s
                """,
                [FakeEmbedder.model_key, org.id],
            )
