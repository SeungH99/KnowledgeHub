import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearFolderCache } from "./folder-cache";
import { findFolderChain } from "./folder-path";
import { moveFolder } from "./library";

const ORG = "11111111-1111-4111-8111-111111111111";
const tree: Record<string, { id: string; parent_id: string | null; name: string; has_children: boolean }[]> = {
  "": [{ id: "root", parent_id: null, name: "새봄유통", has_children: true }],
  root: [
    { id: "purchase", parent_id: "root", name: "구매 규정", has_children: true },
    { id: "sales", parent_id: "root", name: "영업 매뉴얼", has_children: false },
  ],
  purchase: [{ id: "approval", parent_id: "purchase", name: "승인", has_children: false }],
};
let asked: string[];

beforeEach(() => {
  asked = [];
  clearFolderCache();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const parent = new URL(url, "http://x").searchParams.get("parent_id") ?? "";
      asked.push(parent);
      const results = tree[parent] ?? [];
      return new Response(JSON.stringify({ count: results.length, next: null, previous: null, results }), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("findFolderChain", () => {
  it("returns the folders from the root down to the target and the folder lists it read on the way", async () => {
    const found = await findFolderChain(ORG, "approval");
    expect(found?.chain.map((folder) => folder.name)).toEqual(["새봄유통", "구매 규정", "승인"]);
    expect([...(found?.childrenByParent.keys() ?? [])]).toEqual(["root", "purchase"]);
  });

  it("is just the root when the root is the target, without reading children", async () => {
    const found = await findFolderChain(ORG, "root");
    expect(found?.chain.map((folder) => folder.id)).toEqual(["root"]);
    expect(asked).toEqual([""]);
  });

  it("does not open folders that cannot hold the target and gives up with null when it is not in the tree", async () => {
    expect(await findFolderChain(ORG, "missing")).toBeNull();
    expect(asked).not.toContain("sales");
  });

  it("counts its reads inside a level too, so one wide level cannot run past the cap", async () => {
    const saved = tree.root;
    tree.root = Array.from({ length: 300 }, (_, index) => ({ id: `wide-${index}`, parent_id: "root", name: `폴더 ${index}`, has_children: true }));
    for (let index = 0; index < 300; index += 1) tree[`wide-${index}`] = [];

    try {
      expect(await findFolderChain(ORG, "missing")).toBeNull();
      expect(asked.length).toBeLessThanOrEqual(200);
    } finally {
      tree.root = saved;
    }
  });

  it("answers from the folders it has already read, without asking the server again", async () => {
    await findFolderChain(ORG, "approval");
    asked.length = 0;

    const again = await findFolderChain(ORG, "approval");

    expect(again?.chain.map((folder) => folder.name)).toEqual(["새봄유통", "구매 규정", "승인"]);
    expect(asked).toEqual([]);
  });

  it("reads folders again after one was moved, renamed or deleted here", async () => {
    await findFolderChain(ORG, "approval");
    await moveFolder(ORG, "approval", "sales", "key-1");
    asked.length = 0;

    await findFolderChain(ORG, "approval");

    expect(asked.length).toBeGreaterThan(0);
  });

  it("does not trust what it read a minute ago", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    await findFolderChain(ORG, "approval");
    asked.length = 0;
    vi.setSystemTime(Date.now() + 61_000);

    await findFolderChain(ORG, "approval");
    vi.useRealTimers();

    expect(asked.length).toBeGreaterThan(0);
  });
});
