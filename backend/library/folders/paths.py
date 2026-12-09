"""폴더 경로(ltree) 라벨 규칙(ERD 1절 폴더 경로 불변식, 시스템 아키텍처 5.6).

라벨은 폴더 id의 uuid.hex(소문자 16진수 32자, 하이픈 없음)뿐이다. 사용자 입력은 라벨에 넣지 않는다.
그래서 이름을 바꿔도 경로는 그대로이고, 라벨은 ltree가 받는 문자(영숫자와 밑줄)만 쓴다.
"""


def label_of(folder_id):
    return folder_id.hex


def child_path(parent_path, folder_id):
    """부모 경로 뒤에 자기 라벨을 붙인다. 부모가 없으면(루트) 라벨 하나다."""
    label = label_of(folder_id)
    return f"{parent_path}.{label}" if parent_path else label
