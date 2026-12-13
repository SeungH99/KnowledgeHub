import { EditorState, type Extension } from "@codemirror/state";

// 원문 편집기의 글자 왕복. CodeMirror는 기본으로 모든 줄바꿈(\r\n, \r, \n)을 \n으로 바꿔 담으므로, 그대로 두면 CRLF 파일을 열고 저장만 해도 바이트가 달라진다.
// 파일이 쓰는 줄바꿈을 찾아 `EditorState.lineSeparator`로 고정하고(그 줄바꿈만 줄 경계로 보고 Enter도 그걸 넣는다), 맨 앞 BOM(U+FEFF)은 편집 글자에서 떼었다가 저장 때 다시 붙인다.
// 서버는 엄격한 UTF-8 파일을 BOM까지 글자 그대로 주고 같은 글자를 같은 바이트로 쓴다(library/editing/source.py). UTF-8이 아닌 파일(CP949)만 저장 때 UTF-8로 바뀐다.

export type LineSeparator = "\n" | "\r\n" | "\r";
export type SourceShape = { bom: boolean; separator: LineSeparator };

const BOM = "\u{feff}";

/** 파일이 쓰는 줄바꿈. CRLF가 맨 LF보다 많거나 같으면 CRLF, \n이 없고 \r만 있으면 \r, 그 밖은 \n이다. */
export function detectSeparator(text: string): LineSeparator {
  let crlf = 0;
  let lf = 0;
  let cr = 0;
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (char === "\r") {
      if (text[index + 1] === "\n") {
        crlf += 1;
        index += 1;
      } else cr += 1;
    } else if (char === "\n") lf += 1;
  }
  if (crlf > 0 && crlf >= lf) return "\r\n";
  if (lf > 0 || crlf > 0) return "\n";
  return cr > 0 ? "\r" : "\n";
}

/** 서버에서 받은 원문을 편집 글자와 모양(BOM, 줄바꿈)으로 가른다. */
export function openSource(raw: string): { text: string; shape: SourceShape } {
  const bom = raw.startsWith(BOM);
  const text = bom ? raw.slice(BOM.length) : raw;
  return { text, shape: { bom, separator: detectSeparator(text) } };
}

/** 편집 글자를 서버에 보낼 원문으로 되돌린다. */
export function closeSource(text: string, shape: SourceShape): string {
  return shape.bom ? BOM + text : text;
}

/** 이 모양의 파일을 담는 CodeMirror 상태 확장. 줄 경계를 파일의 줄바꿈 하나로 고정한다. */
export function sourceExtensions(shape: SourceShape): Extension {
  return EditorState.lineSeparator.of(shape.separator);
}
