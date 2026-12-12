/** 쪽 배율의 아래한도(CSS px / pt). 10pt 본문이 12.5px로 읽힌다. 400px 옆 패널에서 너비에 맞추면 0.6배라 글자가 5px로 깨지던 문제를 막는다. */
export const PDF_MIN_SCALE = 1.25;

/** 너비에 맞추되 `minScale` 밑으로는 내려가지 않는다. 한도에 걸리면 쪽이 상자보다 넓어져 상자 안에서 가로로 스크롤한다. */
export function pageScale({ fitWidth, naturalWidth, minScale = 0 }: { fitWidth: number; naturalWidth: number; minScale?: number }): number {
  return Math.max(Math.max(fitWidth, 1) / naturalWidth, minScale);
}
