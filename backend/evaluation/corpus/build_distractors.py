"""방해 문서를 만든다: `python -m evaluation.corpus.build_distractors` (표준 라이브러리만 쓴다). md·txt 파일과 목록 `manifest_distractors.json`을 쓰고, PDF는 `build_pdfs`가 만든다."""

import json
import sys

from evaluation.corpus import FILES, ROOT, distractors


def main():
    FILES.mkdir(parents=True, exist_ok=True)
    entries = distractors.plan()
    for entry in entries:
        content = distractors.render(entry)
        if not entry["file"].endswith(".pdf"):
            (FILES / entry["file"]).write_text(content, encoding="utf-8", newline="\n")
    documents = [{k: v for k, v in entry.items() if k != "index"} for entry in entries]
    manifest = {"note": "distractors.py가 결정적으로 만든 가상 방해 문서. 손으로 고치지 않는다.", "documents": documents}
    (ROOT / "manifest_distractors.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(entries)} distractor documents")


if __name__ == "__main__":
    sys.exit(main())
