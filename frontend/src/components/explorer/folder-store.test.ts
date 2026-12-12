import { describe, expect, it } from "vitest";
import type { FolderItem } from "@/lib/api/library";
import { emptyStore, folderStoreReducer, visibleRows, type FolderStore } from "./folder-store";

const f = (id: string, parent: string | null, name: string, has = false): FolderItem => ({ id, parent_id: parent, name, has_children: has });

function loaded(): FolderStore {
  let s = folderStoreReducer(emptyStore, { type: "rootLoaded", folders: [f("root", null, "새봄유통", true)] });
  s = folderStoreReducer(s, { type: "childrenLoaded", parentId: "root", folders: [f("b", "root", "나", true), f("a", "root", "가"), f("c", "root", "다", true)] });
  s = folderStoreReducer(s, { type: "childrenLoaded", parentId: "b", folders: [f("b1", "b", "나-1")] });
  return s;
}
const ids = (s: FolderStore, id: string) => s.nodes[id].children;

describe("folderStoreReducer", () => {
  it("keeps children in natural Korean order and marks the root ready", () => {
    const s = loaded();
    expect(s.rootStatus).toBe("ready");
    expect(s.rootId).toBe("root");
    expect(ids(s, "root")).toEqual(["a", "b", "c"]);
  });

  it("tracks loading and failure of one folder's children without touching the rest", () => {
    let s = folderStoreReducer(loaded(), { type: "childrenLoading", parentId: "a" });
    expect(s.nodes.a.status).toBe("loading");
    s = folderStoreReducer(s, { type: "childrenFailed", parentId: "a" });
    expect(s.nodes.a.status).toBe("error");
    expect(s.nodes.b.status).toBe("idle");
  });

  it("adds a created folder to a loaded parent in sorted place and marks the parent as having children", () => {
    const s = folderStoreReducer(loaded(), { type: "created", folder: f("n", "a", "새") });
    expect(s.nodes.a.folder.has_children).toBe(true);
    expect(s.nodes.a.children).toBeNull();
    const t = folderStoreReducer(s, { type: "created", folder: f("m", "root", "라") });
    expect(ids(t, "root")).toEqual(["a", "b", "c", "m"]);
  });

  it("adds a created folder to the children of a loaded parent", () => {
    const s = folderStoreReducer(loaded(), { type: "created", folder: f("b0", "b", "가나") });
    expect(ids(s, "b")).toEqual(["b0", "b1"]);
  });

  it("renames in place and re-sorts the parent's children", () => {
    const s = folderStoreReducer(loaded(), { type: "renamed", folder: f("a", "root", "하") });
    expect(s.nodes.a.folder.name).toBe("하");
    expect(ids(s, "root")).toEqual(["b", "c", "a"]);
  });

  it("moves a folder out of the old parent and into the loaded new parent, keeping its own children", () => {
    const withC = folderStoreReducer(loaded(), { type: "childrenLoaded", parentId: "c", folders: [] });
    const s = folderStoreReducer(withC, { type: "moved", folder: f("b", "c", "나", true), oldParentId: "root" });
    expect(ids(s, "root")).toEqual(["a", "c"]);
    expect(ids(s, "c")).toEqual(["b"]);
    expect(ids(s, "b")).toEqual(["b1"]);
    expect(s.nodes.b.folder.parent_id).toBe("c");
  });

  it("clears has_children of an old parent that became empty, and keeps an unloaded new parent unloaded", () => {
    const s = folderStoreReducer(loaded(), { type: "moved", folder: f("b1", "a", "나-1"), oldParentId: "b" });
    expect(s.nodes.b.folder.has_children).toBe(false);
    expect(s.nodes.b.children).toEqual([]);
    expect(s.nodes.a.folder.has_children).toBe(true);
    expect(s.nodes.a.children).toBeNull();
  });

  it("deletes a folder and its subtree from the cache and updates the parent", () => {
    const s = folderStoreReducer(loaded(), { type: "deleted", id: "b" });
    expect(ids(s, "root")).toEqual(["a", "c"]);
    expect(s.nodes.b).toBeUndefined();
    expect(s.nodes.b1).toBeUndefined();
  });

  it("clears the parent's has_children when its last child is deleted", () => {
    const s = folderStoreReducer(loaded(), { type: "deleted", id: "b1" });
    expect(s.nodes.b.folder.has_children).toBe(false);
    expect(s.nodes.b.children).toEqual([]);
  });

  it("starts over on reset", () => {
    expect(folderStoreReducer(loaded(), { type: "reset" })).toEqual(emptyStore);
  });
});

describe("visibleRows", () => {
  it("flattens the open folders with level, set size and position, and hides the children of closed folders", () => {
    const rows = visibleRows(loaded(), new Set(["root"]));
    expect(rows.map((r) => (r.kind === "folder" ? [r.id, r.level, r.setSize, r.posInSet] : [r.kind]))).toEqual([
      ["root", 1, 1, 1],
      ["a", 2, 3, 1],
      ["b", 2, 3, 2],
      ["c", 2, 3, 3],
    ]);
    const open = visibleRows(loaded(), new Set(["root", "b"]));
    expect(open.map((r) => (r.kind === "folder" ? r.id : r.kind))).toEqual(["root", "a", "b", "b1", "c"]);
    expect(open.find((r) => r.kind === "folder" && r.id === "b")).toMatchObject({ expanded: true, hasChildren: true, parentId: "root" });
  });

  it("shows one skeleton row under a folder that is loading and a retry row under one that failed", () => {
    let s = folderStoreReducer(loaded(), { type: "childrenLoading", parentId: "a" });
    s = folderStoreReducer(s, { type: "created", folder: f("a1", "a", "가1") });
    s = folderStoreReducer(s, { type: "childrenLoading", parentId: "c" });
    expect(visibleRows(s, new Set(["root", "c"])).map((r) => r.kind)).toEqual(["folder", "folder", "folder", "folder", "skeleton"]);
    s = folderStoreReducer(s, { type: "childrenFailed", parentId: "c" });
    const rows = visibleRows(s, new Set(["root", "c"]));
    expect(rows[rows.length - 1]).toMatchObject({ kind: "retry", parentId: "c", level: 3 });
  });
});
