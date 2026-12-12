// 위치(locator) 다루기. 5개 종류(page, heading, sheet_range, slide, line)의 정의는 백엔드 library/formats/locator.py 한 곳이고, 여기서는 모양을 다시 검증하지 않고 읽기만 한다.
// 서버가 판정하는 것은 위치가 아니라 접근이므로 화면이 아는 위치는 강조에만 쓴다.

export type Locator = Record<string, unknown> & { kind: string };

const KINDS = new Set(["page", "heading", "sheet_range", "slide", "line"]);

export function isLocator(value: unknown): value is Locator {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value) && KINDS.has((value as { kind?: unknown }).kind as string);
}

function sorted(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sorted);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .map(([key, item]) => [key, sorted(item)]),
    );
  }
  return value;
}

/** 키 순서와 상관없이 같은 위치는 같은 문자열(백엔드 `anchor()`와 같은 정렬 JSON). 저장 HTML의 `data-loc` 값과 대조할 때 쓴다. */
export const anchorOf = (locator: unknown): string => JSON.stringify(sorted(locator));

export const sameLocator = (a: unknown, b: unknown): boolean => anchorOf(a) === anchorOf(b);

export function locatorPage(locator: unknown): number | null {
  if (!isLocator(locator) || locator.kind !== "page") return null;
  const page = locator.page;
  return typeof page === "number" && Number.isInteger(page) && page >= 1 ? page : null;
}

/** KH-S10 주소의 `loc` 값들(위치 JSON, 여러 개 가능). 읽을 수 없거나 모르는 종류는 건너뛴다. */
export function locatorsFromParams(params: URLSearchParams | null): Locator[] {
  const found: Locator[] = [];
  for (const raw of params?.getAll("loc") ?? []) {
    try {
      const parsed: unknown = JSON.parse(raw);
      if (isLocator(parsed)) found.push(parsed);
    } catch {
      // JSON이 아니면 건너뛴다.
    }
  }
  return found;
}

/** 위치 한 줄(백엔드 `label()`과 같다). 모르는 모양이면 null. 열람 화면 머리의 "v3 · 2쪽"에 쓴다. */
export function locatorLabel(locator: unknown): string | null {
  if (!isLocator(locator)) return null;
  if (locator.kind === "page") {
    const page = locatorPage(locator);
    return page === null ? null : `${page}쪽`;
  }
  if (locator.kind === "heading") {
    const path = locator.path;
    return Array.isArray(path) && path.length > 0 && path.every((item) => typeof item === "string" && item) ? path.join(" > ") : null;
  }
  if (locator.kind === "sheet_range") return typeof locator.sheet === "string" && typeof locator.range === "string" ? `${locator.sheet} ${locator.range}` : null;
  if (locator.kind === "slide") return typeof locator.slide === "number" ? `슬라이드 ${locator.slide}` : null;
  if (locator.kind === "line") {
    const { start, end } = locator;
    if (typeof start !== "number" || typeof end !== "number") return null;
    return start === end ? `${start}줄` : `${start}~${end}줄`;
  }
  return null;
}
