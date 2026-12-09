"""한 파일의 처리 단계(시스템 아키텍처 5.3절): parse() -> to_html() -> nh3 정화 -> 위치 정합 검사 -> 청킹.

색인 워커(이슈 6)가 파싱 자식 프로세스 안에서 이 함수를 부른다. 임베딩과 DB 쓰기는 이 함수 밖이다(DB 모델 없음).
정합 검사가 어긋나면 consistency.LocatorMismatch(작업 실패 코드 LOCATOR_MISMATCH)를 던진다.
"""

from dataclasses import dataclass

from library.formats import chunking, consistency, registry, sanitize


class FormatNotEnabled(Exception):
    """이 배포에 켜지지 않은 형식이다."""


@dataclass(frozen=True)
class Processed:
    blocks: list
    html: str
    chunks: list


def process(format_name, path):
    if format_name not in {definition.name for definition in registry.enabled_formats()}:
        raise FormatNotEnabled(format_name)
    module = registry.format_module(format_name)
    blocks = module.parse(path)
    html = sanitize.sanitize_html(module.to_html(blocks))
    consistency.check_locators_match(blocks, html)
    return Processed(blocks=blocks, html=html, chunks=chunking.chunk_blocks(format_name, blocks))
