"""평가 세계 만들기(이슈 18): 가상 조직·계정(`seed_demo`와 같은 `seed_world`)에 시드 코퍼스를 실제 업로드·색인 경로로 올린다.

경로: 묶음 등록(`create_upload_batch`, 폴더와 문서 행) -> 원본 저장(`storage.store`) -> 파일 접수(`attach_file`, 첫 버전과 색인 작업) -> 워커의 처리 함수(`process_job`:
파싱 -> 청킹 -> 임베딩 -> 청크 쓰기 -> 활성 전환). 임베더와 파서는 호출하는 쪽이 고른다: 시드 명령은 설정의 임베더와 파싱 자식 프로세스를, 평가 도구는 녹화 임베더와
같은 파서 코드를 프로세스 안에서 쓴다(청크 크기를 바꿔 가며 다시 올리려고). 이미 있는 문서는 내용이 같으면 건드리지 않고 다르면 새 버전으로 올린다(멱등).
"""

import hashlib
import uuid
from pathlib import Path
from dataclasses import dataclass, field

from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test.utils import override_settings

from evaluation import corpus
from library.documents import services, storage
from library.documents.models import Document, DocumentVersion
from library.folders.authority import AdminAuthority
from library.folders.models import Folder
from library.folders.scope import Scope
from library.formats import chunking, pipeline
from library.indexing import queue
from library.indexing.parse_runner import ParseOutput, run_parse
from library.indexing.processor import process_job
from library.upload_batch.services import create_upload_batch
from organizations.management.commands.seed_demo import ACCOUNTS, ORGANIZATIONS, seed_world
from organizations.models import Membership, Role, User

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


def load_documents(world, embedder, *, parse=run_parse, max_chars=None):
    """코퍼스 문서를 올리고 대기 중인 색인 작업을 모두 처리한다. world.documents를 채운다. max_chars는 이 처리 동안 설정 CHUNK_MAX_CHARS를 바꾼다(작업에 규격이 기록된다)."""
    for entry in corpus.documents():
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
    _drain(embedder, parse, max_chars)
    for key, document in world.documents.items():
        world.documents[key] = Document.objects.get(pk=document.pk)
    return world


def _drain(embedder, parse, max_chars):
    context = override_settings(CHUNK_MAX_CHARS=max_chars) if max_chars else override_settings()
    with context:
        while True:
            claim = queue.claim_next(WORKER)
            if claim is None:
                return
            process_job(claim, embedder, parse=parse)


def build_world(embedder, *, max_chars=None, parse=None, password=None, isolated=True):
    """조직·계정을 만들고(이미 있으면 그대로) 코퍼스를 올린다. parse를 안 주면 프로세스 안 파서(청크 크기 max_chars)다.

    isolated(기본)는 무작위 조직 ID와 `eval-` 계정 접두로 개발 DB의 다른 데이터와 섞이지 않는 세계를 만든다(평가 도구와 시험). 시드 명령은 isolated=False로 시연 조직에 올린다.
    """
    prefix = "eval-" if isolated else ""
    organizations = {key: (uuid.uuid4(), name) for key, (_, name) in ORGANIZATIONS.items()} if isolated else None
    # 평가 세계의 계정은 로그인하지 않으므로 비밀번호를 해시하지 않는다(password=None은 쓸 수 없는 비밀번호).
    _, orgs, departments, users = seed_world(password, organizations=organizations, username_prefix=prefix)
    built = World(dict(orgs), dict(departments), dict(users), username_prefix=prefix)
    return load_documents(built, embedder, parse=parse or in_process_parse(max_chars), max_chars=max_chars)
