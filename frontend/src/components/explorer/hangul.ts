// 한글 글자 입력 이름 찾기(트리)를 위한 자모 처리. IME가 켜진 채 편집할 수 없는 요소(트리 행)에서 글자를 치면 브라우저는
// key "Process"와 물리 키(code)만 주고 완성된 글자를 주지 않는다. 그래서 이름과 입력을 모두 자모 열로 풀어 앞부분을 비교한다.
// 두벌식 자판을 가정한다(그 밖의 자판은 영문 키로 인식하지 못하면 찾기가 동작하지 않는다).

const CHO = ["ㄱ", "ㄲ", "ㄴ", "ㄷ", "ㄸ", "ㄹ", "ㅁ", "ㅂ", "ㅃ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅉ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"];
const JUNG = ["ㅏ", "ㅐ", "ㅑ", "ㅒ", "ㅓ", "ㅔ", "ㅕ", "ㅖ", "ㅗ", "ㅗㅏ", "ㅗㅐ", "ㅗㅣ", "ㅛ", "ㅜ", "ㅜㅓ", "ㅜㅔ", "ㅜㅣ", "ㅠ", "ㅡ", "ㅡㅣ", "ㅣ"];
const JONG = ["", "ㄱ", "ㄲ", "ㄱㅅ", "ㄴ", "ㄴㅈ", "ㄴㅎ", "ㄷ", "ㄹ", "ㄹㄱ", "ㄹㅁ", "ㄹㅂ", "ㄹㅅ", "ㄹㅌ", "ㄹㅍ", "ㄹㅎ", "ㅁ", "ㅂ", "ㅂㅅ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"];

const KEYS: Record<string, [string, string?]> = {
  KeyQ: ["ㅂ", "ㅃ"], KeyW: ["ㅈ", "ㅉ"], KeyE: ["ㄷ", "ㄸ"], KeyR: ["ㄱ", "ㄲ"], KeyT: ["ㅅ", "ㅆ"], KeyY: ["ㅛ"], KeyU: ["ㅕ"], KeyI: ["ㅑ"], KeyO: ["ㅐ", "ㅒ"], KeyP: ["ㅔ", "ㅖ"],
  KeyA: ["ㅁ"], KeyS: ["ㄴ"], KeyD: ["ㅇ"], KeyF: ["ㄹ"], KeyG: ["ㅎ"], KeyH: ["ㅗ"], KeyJ: ["ㅓ"], KeyK: ["ㅏ"], KeyL: ["ㅣ"],
  KeyZ: ["ㅋ"], KeyX: ["ㅌ"], KeyC: ["ㅊ"], KeyV: ["ㅍ"], KeyB: ["ㅠ"], KeyN: ["ㅜ"], KeyM: ["ㅡ"],
};

/** 물리 키 하나가 두벌식에서 치는 자모. 글자 키가 아니면 null. */
export function jamoOfKey(code: string, shift: boolean): string | null {
  const entry = KEYS[code];
  if (!entry) return null;
  return shift && entry[1] ? entry[1] : entry[0];
}

/** 글자열을 자모 열로 푼다. 한글 음절은 초성, 중성, 종성으로(겹모음과 겹받침은 두 자모로), 영문은 소문자로, 그 밖은 그대로다. */
export function toJamo(text: string): string {
  let out = "";
  for (const char of text) {
    const code = char.codePointAt(0) as number;
    if (code >= 0xac00 && code <= 0xd7a3) {
      const index = code - 0xac00;
      out += CHO[Math.floor(index / 588)] + JUNG[Math.floor((index % 588) / 28)] + JONG[index % 28];
    } else out += char.toLowerCase();
  }
  return out;
}
