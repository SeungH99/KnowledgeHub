"""색인 워커(시스템 아키텍처 5.3, OPEN-07·12): 작업 가져오기와 임대(queue), 파싱 자식 프로세스(parse_runner, parse_child),
활성 전환(activation), 청크 쓰기(chunk_writer), 한 작업의 처리(processor), 워커 반복(worker).

이 패키지의 `__init__`은 비워 둔다. 파싱 자식 프로세스가 `python -m library.indexing.parse_child`로 시작할 때 이 파일이 먼저 불려 오고,
파서 import 전에 RLIMIT_AS를 걸어야 하기 때문이다.
"""
