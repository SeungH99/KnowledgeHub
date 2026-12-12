import { describe, expect, it } from "vitest";
import { anchorOf, locatorsFromParams, locatorPage, sameLocator } from "./locator";

describe("anchorOf (백엔드 library/formats/locator.py anchor와 같은 정렬 JSON)", () => {
  it("sorts keys at every level and drops spaces, keeping non-ASCII as is", () => {
    expect(anchorOf({ kind: "heading", para: 2, path: ["3. 거래처 등록", "하위"] })).toBe('{"kind":"heading","para":2,"path":["3. 거래처 등록","하위"]}');
    expect(anchorOf({ para: 1, kind: "page", bbox: { y1: 4, x0: 1, y0: 2, x1: 3 }, page: 2 })).toBe('{"bbox":{"x0":1,"x1":3,"y0":2,"y1":4},"kind":"page","page":2,"para":1}');
  });

  it("compares two locators regardless of key order", () => {
    expect(sameLocator({ kind: "line", start: 1, end: 2 }, { end: 2, start: 1, kind: "line" })).toBe(true);
    expect(sameLocator({ kind: "line", start: 1, end: 2 }, { kind: "line", start: 1, end: 3 })).toBe(false);
  });
});

describe("locatorsFromParams (KH-S10 주소의 loc 값)", () => {
  it("reads every loc value that is a JSON locator object and skips the rest", () => {
    const params = new URLSearchParams();
    params.append("loc", JSON.stringify({ kind: "page", page: 3, para: 1 }));
    params.append("loc", "not json");
    params.append("loc", JSON.stringify([1, 2]));
    params.append("loc", JSON.stringify({ kind: "unknown" }));
    params.append("loc", JSON.stringify({ kind: "line", start: 4, end: 5 }));
    expect(locatorsFromParams(params)).toEqual([
      { kind: "page", page: 3, para: 1 },
      { kind: "line", start: 4, end: 5 },
    ]);
  });
});

describe("locatorPage", () => {
  it("is the page number of a page locator and null for other kinds", () => {
    expect(locatorPage({ kind: "page", page: 4, para: 1 })).toBe(4);
    expect(locatorPage({ kind: "slide", slide: 2 })).toBeNull();
  });
});
