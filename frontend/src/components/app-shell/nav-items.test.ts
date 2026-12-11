import { describe, expect, it } from "vitest";
import { isCurrent, navItemsFor } from "./nav-items";

const ORG = "11111111-1111-4111-8111-111111111111";

describe("navItemsFor (DR1: 메뉴는 역할마다 다르다)", () => {
  it("ADMIN sees 질의, 문서 관리 and 접근 판정 확인", () => {
    expect(navItemsFor("ADMIN").map((item) => item.label)).toEqual(["질의", "문서 관리", "접근 판정 확인"]);
  });

  it.each(["MEMBER", "DEMO"] as const)("%s sees 질의 and 문서 only (the read-only explorer, no admin menu)", (role) => {
    expect(navItemsFor(role).map((item) => item.label)).toEqual(["질의", "문서"]);
  });

  it("uses the Icon card's menu icons", () => {
    expect(navItemsFor("ADMIN").map((item) => item.icon)).toEqual(["message-square", "files", "shield-check"]);
  });

  it("links into the current organization", () => {
    expect(navItemsFor("ADMIN").map((item) => item.href(ORG))).toEqual([`/o/${ORG}/ask`, `/o/${ORG}/documents`, `/o/${ORG}/access-check`]);
  });
});

describe("isCurrent", () => {
  const [ask, documents] = navItemsFor("MEMBER");

  it("matches the screen and everything beneath it (a reopened conversation is still 질의)", () => {
    expect(isCurrent(ask, `/o/${ORG}/ask`, ORG)).toBe(true);
    expect(isCurrent(ask, `/o/${ORG}/ask/abc`, ORG)).toBe(true);
    expect(isCurrent(documents, `/o/${ORG}/documents`, ORG)).toBe(true);
  });

  it("does not match a sibling or another organization", () => {
    expect(isCurrent(ask, `/o/${ORG}/documents`, ORG)).toBe(false);
    expect(isCurrent(ask, `/o/${ORG}/asking`, ORG)).toBe(false);
    expect(isCurrent(ask, `/o/other/ask`, ORG)).toBe(false);
  });
});
