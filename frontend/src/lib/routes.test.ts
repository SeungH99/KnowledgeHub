import { describe, expect, it } from "vitest";
import type { Session } from "./api/auth";
import { accessCheckPath, askPath, documentsPath, landingPath, loginPath, safeNext, viewPath } from "./routes";

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const session = (...ids: string[]): Session => ({
  user_id: "1",
  user: { display_name: "김서연" },
  organizations: ids.map((id, index) => ({ id, name: `조직 ${index}`, role: "MEMBER" as const })),
});

describe("route helpers", () => {
  it("builds the paths from the screen definition", () => {
    expect(askPath(A)).toBe(`/o/${A}/ask`);
    expect(documentsPath(A)).toBe(`/o/${A}/documents`);
    expect(accessCheckPath(A)).toBe(`/o/${A}/access-check`);
  });

  it("loginPath remembers where to come back to and whether the session expired", () => {
    expect(loginPath()).toBe("/login");
    expect(loginPath({ next: `/o/${A}/documents` })).toBe(`/login?next=${encodeURIComponent(`/o/${A}/documents`)}`);
    expect(loginPath({ next: `/o/${A}/ask`, expired: true })).toBe(`/login?expired=1&next=${encodeURIComponent(`/o/${A}/ask`)}`);
  });
});

describe("landingPath (KH-S01 동작)", () => {
  it("one organization goes straight to the question screen", () => {
    expect(landingPath(session(A))).toBe(askPath(A));
  });

  it("several organizations go to organization selection", () => {
    expect(landingPath(session(A, B))).toBe("/organizations");
  });

  it("no organization stays put: the screen shows the no-organization state", () => {
    expect(landingPath(session())).toBeNull();
  });
});

describe("safeNext (복귀 위치)", () => {
  it("accepts a path inside an organization the user still belongs to", () => {
    expect(safeNext(`/o/${A}/documents`, session(A, B))).toBe(`/o/${A}/documents`);
    expect(safeNext(`/o/${A}/ask/c1?source=t1.c1`, session(A))).toBe(`/o/${A}/ask/c1?source=t1.c1`);
  });

  it("refuses an organization the user does not belong to (no hint that it exists)", () => {
    expect(safeNext(`/o/${B}/ask`, session(A))).toBeNull();
  });

  it.each([
    ["//evil.example/o/x"],
    ["https://evil.example/"],
    ["/\\evil.example"],
    ["javascript:alert(1)"],
    ["/login"],
    ["/organizations"],
    ["/o/not-a-uuid/ask"],
    [""],
    [null],
  ])("refuses %s (open-redirect guard)", (value) => {
    expect(safeNext(value as string | null, session(A))).toBeNull();
  });
});

describe("askInFolderPath", () => {
  it("opens the ask screen with the folder id in the query", async () => {
    const { askInFolderPath } = await import("./routes");
    expect(askInFolderPath("o1", "f1")).toBe("/o/o1/ask?folder=f1");
  });
});

describe("viewPath (KH-S10 열람 전용 문서 화면)", () => {
  it("is /o/{orgId}/view/{documentId} without a query when nothing is cited", () => {
    expect(viewPath(A, B)).toBe(`/o/${A}/view/${B}`);
  });

  it("carries the cited version and every cited location as the query", () => {
    const url = viewPath(A, B, { versionId: "v-1", locators: [{ kind: "page", page: 2, para: 1 }, { kind: "line", start: 1, end: 2 }] });
    const params = new URL(url, "http://x").searchParams;
    expect(url.startsWith(`/o/${A}/view/${B}?`)).toBe(true);
    expect(params.get("version_id")).toBe("v-1");
    expect(params.getAll("loc").map((raw) => JSON.parse(raw))).toEqual([{ kind: "page", page: 2, para: 1 }, { kind: "line", start: 1, end: 2 }]);
  });
});
