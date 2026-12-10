"""`search` 공개 함수의 첫 인자. 누가(사용자) 어느 조직에서, 선택으로 어느 폴더 아래만 볼지를 담는다(시스템 아키텍처 2절, 3.2).

`folder_id`는 폴더 범위 질문의 조건 6이다. 범위는 권한을 대신하지 않고 조건 하나를 더 거는 것이다. 없는·숨은·다른 조직 폴더 ID는
빈 집합이 될 뿐이라 빈 범위와 구별되지 않는다(T11).
"""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class AccessScope:
    org_id: UUID
    user_id: int
    folder_id: UUID | None = None
