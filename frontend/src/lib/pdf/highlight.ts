// PDF 근거 강조의 좌표 변환. 백엔드 bbox(library/formats/pdf.py)는 pt 단위이고 쪽 왼쪽 위가 원점, y는 아래로 늘어난다(pdfplumber top/bottom).
// 쪽 자체의 회전은 이미 반영돼 있어 pdf.js `getViewport({ scale: 1 })`의 크기(회전 포함)와 같은 평면이다. 그러므로 PDF 사용자 공간(왼쪽 아래 원점)처럼 y를 뒤집지 않고 scale을 곱하기만 한다.
// 뷰어가 쪽을 더 돌리면(rotation, 시계 방향) 그 회전만큼 점을 옮긴다.

export type Bbox = { x0: number; y0: number; x1: number; y1: number };
export type Rect = { left: number; top: number; width: number; height: number };

const isNumber = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);

/** 쪽 위치(locator)의 bbox. 없거나 모양이 틀리면 null(강조 없이 쪽만 연다). */
export function bboxFromLocator(locator: unknown): Bbox | null {
  if (!locator || typeof locator !== "object") return null;
  const value = locator as Record<string, unknown>;
  if (value.kind !== "page" || !value.bbox || typeof value.bbox !== "object") return null;
  const { x0, y0, x1, y1 } = value.bbox as Record<string, unknown>;
  if (!isNumber(x0) || !isNumber(y0) || !isNumber(x1) || !isNumber(y1)) return null;
  if (x0 > x1 || y0 > y1) return null;
  return { x0, y0, x1, y1 };
}

type Options = {
  /** 회전 전 쪽의 자연 크기(pt). */
  width: number;
  height: number;
  /** 화면 배율(CSS px / pt). */
  scale: number;
  /** 쪽을 더 돌린 각도(시계 방향, 90의 배수). 기본 0. */
  rotation?: number;
};

const clamp = (value: number, max: number) => Math.min(Math.max(value, 0), max);

export function highlightRect(bbox: Bbox, { width, height, scale, rotation = 0 }: Options): Rect {
  const x0 = clamp(bbox.x0, width);
  const x1 = clamp(bbox.x1, width);
  const y0 = clamp(bbox.y0, height);
  const y1 = clamp(bbox.y1, height);
  const turns = ((Math.round(rotation / 90) % 4) + 4) % 4;
  // 시계 방향 90도: (x, y) -> (height - y, x). 모서리 두 점을 옮긴 뒤 작은 쪽을 왼쪽 위로 잡는다.
  const point = (x: number, y: number): [number, number] => {
    if (turns === 1) return [height - y, x];
    if (turns === 2) return [width - x, height - y];
    if (turns === 3) return [y, width - x];
    return [x, y];
  };
  const [ax, ay] = point(x0, y0);
  const [bx, by] = point(x1, y1);
  return {
    left: Math.min(ax, bx) * scale,
    top: Math.min(ay, by) * scale,
    width: Math.abs(bx - ax) * scale,
    height: Math.abs(by - ay) * scale,
  };
}
