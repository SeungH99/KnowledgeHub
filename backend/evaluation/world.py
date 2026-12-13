"""평가 세계 만들기(이슈 18): 가상 조직·계정(`seed_demo`와 같은 `seed_world`)에 시드 코퍼스를 실제 업로드·색인 경로로 올린다.

경로: 묶음 등록(`create_upload_batch`, 폴더와 문서 행) -> 원본 저장(`storage.store`) -> 파일 접수(`attach_file`, 첫 버전과 색인 작업) -> 워커의 처리 함수(`process_job`:
파싱 -> 청킹 -> 임베딩 -> 청크 쓰기 -> 활성 전환). 임베더와 파서는 호출하는 쪽이 고른다: 시드 명령은 설정의 임베더와 파싱 자식 프로세스를, 평가 도구는 녹화 임베더와
같은 파서 코드를 프로세스 안에서 쓴다(청크 크기를 바꿔 가며 다시 올리려고). 이미 있는 문서는 내용이 같으면 건드리지 않고 다르면 새 버전으로 올린다(멱등).
"""

import hashlib
import time
import uuid
from pathlib import Path
from dataclasses import dataclass, field

from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.test.utils import override_settings

from evaluation import corpus
from library.documents import services, storage
from library.documents.models import Chunk, ChunkEmbedding, Document, DocumentDepartment, DocumentVersion, IndexJob, JobStatus
from library.folders.authority import AdminAuthority
from library.folders.models import Folder
from library.folders.scope import Scope
from library.formats import chunking, pipeline
from library.indexing import queue
from library.indexing.parse_runner import ParseOutput, run_parse
from library.indexing.processor import process_job
from library.upload_batch.services import create_upload_batch
from organizations.management.commands.seed_demo import ACCOUNTS, ORGANIZATIONS, seed_world
from organizations.models import Department, Membership, Organization, Role, User

# 한빛유통에는 seed_demo의 관리자 계정이 없어 문서를 올릴 계정을 따로 둔다(비밀번호 없음, 로그인할 수 없다).
UPLOADERS = {"saebom": "admin-all", "hanbit": "seed-hanbit-admin"}
WORKER = "eval-worker"


@dataclass
class World:
    organizations: dict
    departments: dict
    users: dict  # 접두 없는 계정 이름 -> User
    documents: dict = field(default_factory=dict)  # 코퍼스 키 -> Document
    username_prefix: str = ""

    def membership(self, username):
        """계정의 멤버십(seed_demo가 정한 조직의 것. 개발 DB에는 같은 계정이 다른 조직에도 있을 수 있다)."""
        org_key = ACCOUNTS[username][1] if username in ACCOUNTS else next(k for k, name in UPLOADERS.items() if name == username)
        return Membership.objects.get(org=self.organizations[org_key], user=self.users[username], revoked_at__isnull=True)

    def scope(self, username, folder_id=None):
        from search.scope import AccessScope

        membership = self.membership(username)
        return AccessScope(org_id=membership.org_id, user_id=membership.user_id, folder_id=folder_id)


# 같은 파일(내용 주소 경로)의 파서 출력은 세계를 여러 번 만들 때(청크 크기 비교, 시험) 다시 읽지 않는다. 키에 내용 해시가 들어 있어 파일이 바뀌면 새로 읽는다.
_PARSED = {}


def in_process_parse(max_chars=None):
    """파싱 자식 프로세스 없이 같은 파서 코드(`pipeline.process`)로 읽고 청크 크기만 max_chars로 다시 묶는 `parse` 함수. 같은 파일은 한 번만 읽는다."""

    def parse(format_name, path, *, heartbeat=None):
        key = (format_name, Path(path).name)  # 원본 저장소는 내용 주소(경로 끝이 sha256)라 같은 이름은 같은 내용이다
        if key not in _PARSED:
            _PARSED[key] = pipeline.process(format_name, str(path))
        processed = _PARSED[key]
        chunks = chunking.chunk_blocks(format_name, processed.blocks, max_chars)
        return ParseOutput(blocks=processed.blocks, html=processed.html, chunks=chunks, vm_hwm_kb=0, seconds=0.0)

    return parse


def _ensure_uploader(world, org_key):
    username = UPLOADERS[org_key]
    org = world.organizations[org_key]
    if username not in world.users:
        real = f"{world.username_prefix}{username}"
        user, _ = User.objects.get_or_create(
            username=real, defaults={"first_name": "가상 관리자", "email": f"{real}@example.test", "password": make_password(None)}
        )
        Membership.objects.get_or_create(org=org, user=user, defaults={"role": Role.ADMIN})
        world.users[username] = user
    membership = Membership.objects.get(org=org, user=world.users[username])
    return AdminAuthority(membership=membership, org_all=True, department_ids=frozenset())


def _find_document(org, path):
    *folders, title = path.split("/")
    folder = Folder.objects.filter(org=org, parent__isnull=True).first()
    for name in folders:
        folder = Folder.objects.filter(org=org, parent=folder, name=name, deleted_at__isnull=True).first() if folder else None
    if folder is None:
        return None
    return Document.objects.filter(org=org, folder=folder, title=title, deleted_at__isnull=True).first()


def _upload(authority, file_format, path, content):
    return storage.store(authority.org_id, SimpleUploadedFile(path.rsplit("/", 1)[-1], content))


def existing_world():
    """`seed_demo`가 만든 시연 조직·부서·계정을 읽는다(시드 명령용). 조직이 없으면 LookupError."""
    organizations = {}
    for key, (org_id, _) in ORGANIZATIONS.items():
        organizations[key] = Organization.objects.filter(pk=org_id).first()
        if organizations[key] is None:
            raise LookupError(key)
    departments = {(key, d.name): d for key, org in organizations.items() for d in Department.objects.filter(org=org)}
    users = {username: User.objects.get(username=username) for username in ACCOUNTS}
    return World(organizations, departments, users)


class IndexingFailed(Exception):
    """색인 작업이 실패해 코퍼스가 일부만 올라갔다. 메시지에 실패 코드와 문서 이름을 담는다."""


class IndexingTimeout(Exception):
    """다른 워커가 처리 중인 색인 작업이 제한 시간 안에 끝나지 않았다."""


def _await_indexed(documents, embedder, parse, max_chars, wait_seconds, sleep):
    """올린 문서의 색인 작업이 모두 끝날 때까지 기다린다. 이 프로세스가 가져갈 수 있는 작업은 처리하고, 다른 워커가 쥔 작업은 끝나기를 기다린다. 실패한 작업이 있으면 IndexingFailed다."""
    waited = 0
    while True:
        jobs = IndexJob.objects.filter(document_id__in=[d.pk for d in documents])
        failed = list(jobs.filter(status=JobStatus.FAILED).values_list("failure_code", "document__title"))
        if failed:
            raise IndexingFailed("; ".join(f"{code}: {title}" for code, title in failed))
        if not jobs.filter(status__in=[JobStatus.QUEUED, JobStatus.RUNNING]).exists():
            return
        if waited >= wait_seconds:
            raise IndexingTimeout(f"색인 작업 {jobs.filter(status__in=[JobStatus.QUEUED, JobStatus.RUNNING]).count()}개가 {wait_seconds}초 안에 끝나지 않았습니다.")
        sleep(1)
        waited += 1
        _drain(embedder, parse, max_chars, [d.pk for d in documents])


def load_documents(world, embedder, *, parse=run_parse, max_chars=None, keys=None, wait_seconds=0, sleep=time.sleep):
    """코퍼스 문서(keys가 있으면 그 키만)를 올리고 대기 중인 색인 작업을 모두 처리한다. world.documents를 채운다. max_chars는 이 처리 동안 설정 CHUNK_MAX_CHARS를 바꾼다(작업에 규격이 기록된다)."""
    for entry in corpus.documents():
        if keys is not None and entry.key not in keys:
            continue
        org = world.organizations[entry.org]
        authority = _ensure_uploader(world, entry.org)
        content = entry.path_on_disk.read_bytes()
        existing = _find_document(org, entry.path)
        if existing is not None:
            world.documents[entry.key] = existing
            latest = DocumentVersion.objects.filter(document=existing).order_by("-version_no").first()
            if latest is not None and latest.sha256 == hashlib.sha256(content).hexdigest():
                continue
            with transaction.atomic():
                stored = _upload(authority, entry.format, entry.path, content)
                services.add_version(authority, existing.id, stored, entry.format)
            continue
        department_ids = frozenset(
            world.departments[entry.org, name].id for name in entry.departments
        )
        scope = Scope("ORG" if entry.visibility == "ORG" else "DEPARTMENTS", department_ids)
        with transaction.atomic():
            root = Folder.objects.get(org=org, parent__isnull=True)
            created = create_upload_batch(authority, root.id, scope, [{"relative_path": entry.path, "size": len(content)}])
            document = created.documents[0][1]
            stored = _upload(authority, entry.format, entry.path, content)
            services.attach_file(authority, document.id, stored, entry.format)
        world.documents[entry.key] = document
    _drain(embedder, parse, max_chars, [d.pk for d in world.documents.values()])
    _await_indexed(list(world.documents.values()), embedder, parse, max_chars, wait_seconds, sleep)
    _analyze()
    for key, document in world.documents.items():
        world.documents[key] = Document.objects.get(pk=document.pk)
    return world


def _analyze():
    """방금 쓴 행의 플래너 통계를 갱신한다. 하지 않으면 새로 채운 테이블에서 검색 한 번이 0.3초 이상 걸린다(갱신하면 12배 빠르다).

    library_chunkblock은 일부러 뺀다: 통계가 있으면 재색인의 `DELETE ... WHERE (chunk_id, block_index) IN (서브쿼리)`가 중첩 루프를 골라 9초씩 걸렸다(검색은 이 표를 SQL로 부르지 않는다).
    """
    with connection.cursor() as cursor:
        # 표 이름은 모델에서 읽는다(ACL 조각 표지 문자열을 이 파일에 쓰지 않는다: tests/test_search_single_acl_site.py)
        for model in (Chunk, ChunkEmbedding, Document, DocumentDepartment, Folder):
            cursor.execute(f"ANALYZE {model._meta.db_table}")


def claim_scoped(owner, document_ids):
    """document_ids 문서의 대기 작업 하나를 임대한다(없으면 None). 운영 `queue.claim_next`는 DB의 모든 대기 작업을 가져가므로 평가 도구는 이 함수로 자기 문서의 작업만 가져간다.

    운영 SQL(`claim_next`)은 바꾸지 않고 그 임대 단계(`queue._lease`)만 쓴다. 사용자별 동시 상한과 advisory lock은 건너뛴다(평가 작업은 한 프로세스가 차례로 처리한다).
    """
    with transaction.atomic(), connection.cursor() as cursor:
        job_id = (
            IndexJob.objects.select_for_update(skip_locked=True)
            .filter(document_id__in=list(document_ids), status=JobStatus.QUEUED)
            .order_by("queued_at", "id")
            .values_list("id", flat=True)
            .first()
        )
        if job_id is None:
            return None
        return queue._lease(cursor, job_id, owner)  # noqa: SLF001


def _drain(embedder, parse, max_chars, document_ids):
    """세계 문서의 대기 작업만 처리한다(개발 DB에 쌓인 다른 대기 작업은 건드리지 않는다)."""
    context = override_settings(CHUNK_MAX_CHARS=max_chars) if max_chars else override_settings()
    with context:
        while True:
            claim = claim_scoped(WORKER, document_ids)
            if claim is None:
                return
            process_job(claim, embedder, parse=parse)


def build_world(embedder, *, max_chars=None, parse=None, password=None, isolated=True, wait_seconds=0, sleep=time.sleep, keys=None):
    """조직·계정을 만들고(이미 있으면 그대로) 코퍼스를 올린다. parse를 안 주면 프로세스 안 파서(청크 크기 max_chars)다.

    isolated(기본)는 무작위 조직 ID와 `eval-` 계정 접두로 개발 DB의 다른 데이터와 섞이지 않는 세계를 만든다(평가 도구와 시험). 시드 명령은 isolated=False로 시연 조직에 올린다.
    """
    prefix = "eval-" if isolated else ""
    organizations = {key: (uuid.uuid4(), name) for key, (_, name) in ORGANIZATIONS.items()} if isolated else None
    # 평가 세계의 계정은 로그인하지 않으므로 비밀번호를 해시하지 않는다(password=None은 쓸 수 없는 비밀번호).
    _, orgs, departments, users = seed_world(password, organizations=organizations, username_prefix=prefix)
    built = World(dict(orgs), dict(departments), dict(users), username_prefix=prefix)
    return load_documents(built, embedder, parse=parse or in_process_parse(max_chars), max_chars=max_chars, wait_seconds=wait_seconds, sleep=sleep, keys=keys)
