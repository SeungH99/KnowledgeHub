"""하위 3,700행 안팎 이동: 정합성을 단언하고 걸린 시간은 출력과 기록으로 남긴다(0단계 기준 204~241 ms, 3,718행).

시간은 이 PC와 CI 러너마다 달라서 빡빡한 한도를 걸지 않는다(구현 계획 3번 완료 조건). 느리게 걸려도 멈춘 것이 아니면 통과한다.
실행: `pytest tests/test_folder_move_subtree_timing.py -s`
"""

import time

import pytest

from library.folders.authority import admin_authority
from library.folders.models import Folder
from library.folders.paths import label_of
from library.folders.services import create_folder, move_folder
from organizations.models import Membership
from tests.factories import make_admin, make_org
from tests.folder_helpers import build_subtree, path_violations

pytestmark = pytest.mark.django_db(transaction=True)  # 커밋까지 시간에 넣는다

SUBTREE_ROWS = 3_700  # 옮기는 폴더 자신 + 하위 3,699개
OTHER_ROWS = 6_300  # 폴더 1만 개 규모(0단계 측정과 같다)가 되도록 다른 곳에 둔 폴더
RUNS = 3
HANG_GUARD_SECONDS = 30


def test_moving_a_subtree_of_about_3700_folders_keeps_every_path_consistent(capsys, record_property):
    org = make_org("규모 시험 조직")
    root = Folder.objects.get(org=org, parent__isnull=True)
    admin = admin_authority(Membership.objects.get(org=org, user=make_admin(org).user))
    source = create_folder(admin, root.id, "옮길 폴더")
    first_target = create_folder(admin, root.id, "대상 하나")
    second_target = create_folder(admin, root.id, "대상 둘")
    noise = create_folder(admin, root.id, "다른 폴더들")
    build_subtree(org, source, SUBTREE_ROWS - 1)
    build_subtree(org, noise, OTHER_ROWS - 4)
    total = Folder.objects.filter(org=org).count()
    assert total == 1 + 4 + (SUBTREE_ROWS - 1) + (OTHER_ROWS - 4)  # 루트 + 4개 + 하위 + 나머지

    timings_ms = []
    for run in range(RUNS):
        target = first_target if run % 2 == 0 else second_target
        started = time.perf_counter()
        moved = move_folder(admin, source.id, target.id)
        timings_ms.append((time.perf_counter() - started) * 1000)

        subtree = Folder.objects.filter(org=org, path__descendant_of=moved.path).count()
        assert subtree == SUBTREE_ROWS
        assert moved.path == f"{target.path}.{label_of(source.id)}"
        assert path_violations(org.id) == (0, 0, 0)
    assert Folder.objects.filter(org=org).count() == total

    summary = (
        f"[3,700행 하위 트리 이동] 폴더 {total}개 중 하위 {SUBTREE_ROWS}행, {RUNS}회: "
        + ", ".join(f"{ms:.0f} ms" for ms in timings_ms)
        + " (0단계 기준 3,718행 204~241 ms)"
    )
    record_property("subtree_rows", SUBTREE_ROWS)
    record_property("move_ms", [round(ms, 1) for ms in timings_ms])
    with capsys.disabled():
        print("\n" + summary)
    assert max(timings_ms) < HANG_GUARD_SECONDS * 1000
