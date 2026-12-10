"""묶음 등록 서비스(API 명세서 3절 POST upload-batches/, 시스템 아키텍처 5.2·5.7, ERD 4절, 확장 D31·D60).

한 트랜잭션: 상한 검사 -> 폴더 만들기(위에서 아래, 대상 아래 같은 이름은 합침) -> UploadBatch -> 파일마다 UPLOAD_PENDING 문서와 열람 범위.
"""

import pytest
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from config.api_exceptions import InvalidInput, ProblemError
from library.documents.models import Document, DocumentDepartment
from library.folders.authority import admin_authority
from library.folders.models import Folder, Visibility
from library.folders.scope import Scope
from library.upload_batch import services
from library.upload_batch.models import UploadBatch
from organizations.models import Membership
from tests.factories import make_admin, make_department, make_folder, make_membership, make_org, make_user

pytestmark = pytest.mark.django_db

MIB = 1024 * 1024
ORG_SCOPE = Scope(Visibility.ORG, frozenset())


def authority_of(membership):
    return admin_authority(Membership.objects.get(org=membership.org, user=membership.user))


def item(path, size=1000):
    return {"relative_path": path, "size": size}


@pytest.fixture
def org():
    return make_org("가상조직")


@pytest.fixture
def root(org):
    return Folder.objects.get(org=org, parent__isnull=True)


@pytest.fixture
def admin(org):
    return authority_of(make_admin(org))


def create(admin, folder, items, scope=ORG_SCOPE):
    return services.create_upload_batch(admin, folder.id, scope, items)


def test_each_file_becomes_a_pending_document_in_the_target_folder(org, root, admin):
    result = create(admin, root, [item("가상 구매 절차.pdf"), item("메모.MD"), item("목록.txt")])

    assert [(path, doc.title, doc.format, doc.lifecycle, doc.folder_id) for path, doc in result.documents] == [
        ("가상 구매 절차.pdf", "가상 구매 절차.pdf", "pdf", "UPLOAD_PENDING", root.id),
        ("메모.MD", "메모.MD", "md", "UPLOAD_PENDING", root.id),
        ("목록.txt", "목록.txt", "txt", "UPLOAD_PENDING", root.id),
    ]
    assert result.batch.status == "OPEN"
    assert result.batch.created_by_user_id == admin.user_id
    assert Document.objects.filter(upload_batch=result.batch).count() == 3
    assert all(doc.created_by_user_id == admin.user_id and doc.org_id == org.id for _, doc in result.documents)
    assert all(doc.active_version_id is None and doc.target_index_job_id is None for _, doc in result.documents)


def test_the_batch_scope_is_copied_to_every_document(org, root):
    department = make_department(org, "구매팀")
    other = make_department(org, "영업팀")
    boss = authority_of(make_admin(org))

    result = create(boss, root, [item("a.pdf"), item("b.pdf")], Scope(Visibility.DEPARTMENTS, frozenset({department.id, other.id})))

    for _, document in result.documents:
        assert document.visibility == "DEPARTMENTS"
        assert set(DocumentDepartment.objects.filter(document=document).values_list("department_id", flat=True)) == {
            department.id,
            other.id,
        }


def test_org_scope_documents_have_no_department_rows(org, root, admin):
    result = create(admin, root, [item("a.pdf")])

    assert result.documents[0][1].visibility == "ORG"
    assert not DocumentDepartment.objects.filter(org=org).exists()


def test_folders_are_created_top_down_from_the_relative_paths(org, root, admin):
    result = create(admin, root, [item("구매 규정/2026/승인.pdf"), item("구매 규정/2026/한도.pdf"), item("구매 규정/요약.md")])

    top = Folder.objects.get(org=org, parent=root, name="구매 규정")
    year = Folder.objects.get(org=org, parent=top, name="2026")
    assert top.created_by_user_id == admin.user_id and year.created_by_user_id == admin.user_id
    assert year.path.startswith(top.path + ".") and top.path.startswith(root.path + ".")
    folders = [doc.folder_id for _, doc in result.documents]
    assert folders == [year.id, year.id, top.id]
    assert Folder.objects.filter(org=org, parent=top, name="2026").count() == 1


def test_an_existing_folder_with_the_same_name_receives_the_files_instead_of_a_new_one(org, root, admin):
    existing = make_folder(org, root, "구매 규정")
    inner = make_folder(org, existing, "2026")

    result = create(admin, root, [item("구매 규정/2026/승인.pdf"), item("구매 규정/새 폴더/a.pdf")])

    assert result.documents[0][1].folder_id == inner.id
    created = Folder.objects.get(org=org, parent=existing, name="새 폴더")
    assert result.documents[1][1].folder_id == created.id
    assert Folder.objects.filter(org=org, name="구매 규정").count() == 1


def test_a_soft_deleted_folder_with_the_same_name_is_not_reused(org, root, admin):
    gone = make_folder(org, root, "지운 폴더")
    Folder.objects.filter(id=gone.id).update(deleted_at=timezone.now())

    result = create(admin, root, [item("지운 폴더/a.pdf")])

    assert result.documents[0][1].folder_id != gone.id
    assert Folder.objects.filter(org=org, name="지운 폴더", deleted_at__isnull=True).count() == 1


def test_files_with_unsupported_extensions_are_skipped_with_a_reason(org, root, admin):
    result = create(admin, root, [item("메모.hwp"), item("규정/안내.pdf"), item("확장자 없음"), item("보고.docx")])

    assert [doc.title for _, doc in result.documents] == ["안내.pdf"]  # docx는 1단계에 켜져 있지 않다
    assert result.batch.skipped == [
        {"relative_path": "메모.hwp", "reason": "FILE_UNSUPPORTED_TYPE"},
        {"relative_path": "확장자 없음", "reason": "FILE_UNSUPPORTED_TYPE"},
        {"relative_path": "보고.docx", "reason": "FILE_UNSUPPORTED_TYPE"},
    ]
    batch = UploadBatch.objects.get(id=result.batch.id)
    assert batch.skipped == result.batch.skipped


def test_a_file_over_its_format_cap_is_skipped_and_the_rest_are_created(org, root, admin):
    result = create(admin, root, [item("큼.md", 2 * MIB + 1), item("딱 맞음.md", 2 * MIB), item("큰 PDF.pdf", 25 * MIB)])

    assert [doc.title for _, doc in result.documents] == ["딱 맞음.md", "큰 PDF.pdf"]
    assert result.batch.skipped == [{"relative_path": "큼.md", "reason": "FILE_TOO_LARGE"}]


def test_an_empty_file_is_skipped(org, root, admin):
    result = create(admin, root, [item("빈 파일.txt", 0), item("내용.txt", 5)])

    assert [doc.title for _, doc in result.documents] == ["내용.txt"]
    assert result.batch.skipped == [{"relative_path": "빈 파일.txt", "reason": "FILE_UNSUPPORTED_TYPE"}]


def test_a_folder_with_only_skipped_files_is_not_created(org, root, admin):
    create(admin, root, [item("빈 폴더/메모.hwp"), item("있는 폴더/a.pdf")])

    assert not Folder.objects.filter(org=org, name="빈 폴더").exists()
    assert Folder.objects.filter(org=org, name="있는 폴더").exists()


def test_a_batch_where_everything_is_skipped_still_records_the_batch(org, root, admin):
    result = create(admin, root, [item("a.hwp")])

    assert result.documents == []
    assert len(result.batch.skipped) == 1


def test_more_than_the_file_limit_is_refused_and_nothing_is_created(org, root, admin):
    with pytest.raises(ProblemError) as caught:
        create(admin, root, [item(f"새 폴더/{number}.md") for number in range(51)])

    assert caught.value.problem_code == "LIMIT_EXCEEDED"
    assert caught.value.extra == {"limit_kind": "BATCH_FILES", "next_action": "REPLACE_FILE"}
    assert not UploadBatch.objects.exists() and not Document.objects.exists()
    assert not Folder.objects.filter(org=org, name="새 폴더").exists()


def test_exactly_the_file_limit_is_accepted(org, root, admin):
    result = create(admin, root, [item(f"{number}.md") for number in range(50)])

    assert len(result.documents) == 50


def test_the_total_size_over_the_limit_is_refused(org, root, admin):
    items = [item(f"{number}.pdf", 25 * MIB) for number in range(8)] + [item("마지막.md", 1)]

    with pytest.raises(ProblemError) as caught:
        create(admin, root, items)

    assert caught.value.problem_code == "LIMIT_EXCEEDED"
    assert caught.value.extra == {"limit_kind": "BATCH_BYTES", "next_action": "REPLACE_FILE"}
    assert not Document.objects.exists()


def test_exactly_the_total_size_limit_is_accepted(org, root, admin):
    result = create(admin, root, [item(f"{number}.pdf", 25 * MIB) for number in range(8)])

    assert len(result.documents) == 8


def test_the_limit_is_checked_on_all_submitted_files_including_skipped_ones(org, root, admin):
    # 건너뛸 파일도 클라이언트가 보낸 크기로 센다. 요청 하나가 서버에 주는 일의 크기를 줄이는 상한이다.
    items = [item("큰 PDF.pdf", 100 * MIB), item("다른 PDF.pdf", 101 * MIB)]

    with pytest.raises(ProblemError) as caught:
        create(admin, root, items)

    assert caught.value.extra["limit_kind"] == "BATCH_BYTES"


def test_a_scope_outside_a_department_admins_management_is_refused(org, root):
    mine, theirs = make_department(org, "구매팀"), make_department(org, "영업팀")
    purchasing_admin = authority_of(make_admin(org, mine))

    for scope in (
        ORG_SCOPE,
        Scope(Visibility.DEPARTMENTS, frozenset({theirs.id})),
        Scope(Visibility.DEPARTMENTS, frozenset({mine.id, theirs.id})),
    ):
        with pytest.raises(ProblemError) as caught:
            create(purchasing_admin, root, [item("a.pdf")], scope)
        assert caught.value.problem_code == "SCOPE_NOT_ALLOWED"
    assert not Document.objects.exists() and not UploadBatch.objects.exists()


def test_a_department_admin_can_upload_into_their_own_department_scope(org, root):
    mine = make_department(org, "구매팀")
    purchasing_admin = authority_of(make_admin(org, mine))

    result = create(purchasing_admin, root, [item("구매/a.pdf")], Scope(Visibility.DEPARTMENTS, frozenset({mine.id})))

    assert result.documents[0][1].visibility == "DEPARTMENTS"
    # 만들어진 폴더의 기본 범위는 관리자가 고를 수 있는 값(자기 부서)이다(effective_default_scope).
    created = Folder.objects.get(org=org, name="구매")
    assert created.visibility == "DEPARTMENTS"


def test_an_admin_without_an_admin_scope_cannot_upload(org, root):
    scopeless = authority_of(make_membership(org, make_user(), "ADMIN"))

    with pytest.raises(PermissionDenied):
        create(scopeless, root, [item("a.pdf")])


@pytest.mark.parametrize(
    "path",
    ["", "/절대/경로.pdf", "폴더//중복.pdf", "폴더/", "../밖.pdf", "폴더/../밖.pdf", "./a.pdf", "폴더\\역슬래시.pdf", "제어\u0007문자.pdf", "방향‮덮기.pdf", "x" * 256 + ".pdf"],
)
def test_malformed_relative_paths_are_invalid_input(org, root, admin, path):
    with pytest.raises(InvalidInput) as caught:
        create(admin, root, [item("정상.pdf"), item(path)])

    assert caught.value.errors[0]["field"] == "/items/1/relative_path"
    assert not Document.objects.exists() and not UploadBatch.objects.exists()


def test_a_folder_segment_over_the_folder_name_limit_is_invalid(org, root, admin):
    with pytest.raises(InvalidInput):
        create(admin, root, [item("가" * 201 + "/a.pdf")])


def test_an_empty_item_list_is_invalid(org, root, admin):
    with pytest.raises(InvalidInput):
        create(admin, root, [])


def test_missing_deleted_and_foreign_target_folders_are_not_found(org, root, admin):
    deleted = make_folder(org, root, "지움")
    Folder.objects.filter(id=deleted.id).update(deleted_at=timezone.now())
    foreign = make_folder(make_org("남의 조직"))
    import uuid

    for folder_id in (uuid.uuid4(), deleted.id, foreign.id):
        with pytest.raises(NotFound):
            services.create_upload_batch(admin, folder_id, ORG_SCOPE, [item("a.pdf")])
    assert not UploadBatch.objects.exists()


def test_nothing_is_half_created_when_a_later_step_fails(org, root, admin, monkeypatch):
    # 한 트랜잭션이다: 중간에 실패하면 이미 만든 폴더와 문서가 남지 않는다.
    def boom(*args, **kwargs):
        raise RuntimeError("중간 실패")

    monkeypatch.setattr(services, "_create_documents", boom)

    with pytest.raises(RuntimeError):
        create(admin, root, [item("새 폴더/a.pdf")])

    assert not Folder.objects.filter(org=org, name="새 폴더").exists()
    assert not UploadBatch.objects.exists()
