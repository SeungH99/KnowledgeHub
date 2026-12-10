"""파싱 자식 프로세스의 진입점: `python -m library.indexing.parse_child --format md --input 경로 --result 경로 --rlimit 바이트 --target 모듈:함수`.

시스템 아키텍처 5.3·5.9, 확장 D38. 이 파일은 최상위에서 표준 라이브러리 가벼운 모듈만 불러온다. RLIMIT_AS(주소 공간 상한)를 먼저 걸고 나서
Django 설정과 형식 모듈(pdfplumber, lxml 등 파서)을 불러온다. 한도가 걸리기 전에 파서가 메모리를 잡으면 한도의 뜻이 없다.

결과는 `--result` 파일에 JSON 한 개로 쓴다(stdout은 쓰지 않는다. 라이브러리가 stdout에 찍어도 결과가 섞이지 않는다):
- ok: 블록, 정화 HTML, 청크 크기 목록(청크는 연속한 블록의 묶음)
- failed: 설계된 작업 실패(JobFailure, 코드와 next_action)
- error: 그 밖의 모든 예외(종류는 운영 로그용으로만 적고 부모는 종류로 가르지 않는다)
어느 경우든 자식이 /proc/self/status의 VmHWM(최대 상주 메모리)과 VmPeak(최대 주소 공간)을 직접 보고한다(자식 ru_maxrss에는 부모 피크가 섞인다).
정제 전 오류 문구는 운영 로그(stderr)에만 남고 작업 행에는 들어가지 않는다.
"""

import argparse
import importlib
import json
import os
import resource
import signal
import sys
import traceback


def _vm_kb(field):
    try:
        with open("/proc/self/status", encoding="ascii") as handle:
            for line in handle:
                if line.startswith(field + ":"):
                    return int(line.split()[1])
    except OSError:
        pass
    return None


def _memory_report():
    return {"vm_hwm_kb": _vm_kb("VmHWM"), "vm_peak_kb": _vm_kb("VmPeak")}


def _write_result(path, payload):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)


def _ok_payload(processed):
    return {
        "status": "ok",
        "blocks": [{"text": block.text, "locator": block.locator, "tag": block.tag} for block in processed.blocks],
        "html": processed.html,
        "chunk_sizes": [len(chunk.blocks) for chunk in processed.chunks],
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--format", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--rlimit", required=True, type=int)
    parser.add_argument("--target", required=True)
    parser.add_argument("--wall-clock", type=int, default=0, help="이 초가 지나면 SIGALRM으로 스스로 죽는다(0이면 없음). 부모가 사라진 고아 자식 방지용 안전망이다.")
    args = parser.parse_args(argv)

    resource.setrlimit(resource.RLIMIT_AS, (args.rlimit, args.rlimit))
    if args.wall_clock:
        signal.alarm(args.wall_clock)

    try:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
        import django

        django.setup()
        module_name, function_name = args.target.split(":")
        process = getattr(importlib.import_module(module_name), function_name)
        payload = _ok_payload(process(args.format, args.input))
    except BaseException as error:  # noqa: BLE001 (예외 종류로 가르지 않는다)
        traceback.print_exc(file=sys.stderr)
        code = getattr(error, "code", None)
        if code is not None and getattr(error, "next_action", None) is not None:
            payload = {"status": "failed", "code": code, "next_action": error.next_action}
        else:
            payload = {"status": "error", "error_class": type(error).__name__}
        payload["message"] = str(error)[:500]
    payload.update(_memory_report())
    _write_result(args.result, payload)
    return 0 if payload["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
