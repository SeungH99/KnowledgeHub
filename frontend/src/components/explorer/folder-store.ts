import type { FolderItem } from "@/lib/api/library";
import { sortFolders } from "./tree-model";

// 폴더 트리의 캐시(지연 로딩). 만들기·이름 바꾸기·옮기기·지우기는 영향받는 부모만 고친다(트리 전체를 다시 읽지 않는다).
// 서버가 준 폴더만 담는다. 보이지 않는 폴더를 짐작해 채우지 않는다(KH01).

export type NodeStatus = "idle" | "loading" | "error";
export type FolderNode = {
  folder: FolderItem;
  /** null이면 아직 읽지 않았다. 빈 배열이면 읽었고 자식이 없다. */
  children: string[] | null;
  status: NodeStatus;
};
export type FolderStore = {
  nodes: Record<string, FolderNode>;
  rootId: string | null;
  rootStatus: "loading" | "error" | "ready";
};

export const emptyStore: FolderStore = { nodes: {}, rootId: null, rootStatus: "loading" };

export type StoreAction =
  | { type: "reset" }
  | { type: "rootLoading" }
  | { type: "rootFailed" }
  | { type: "rootLoaded"; folders: FolderItem[] }
  | { type: "childrenLoading"; parentId: string }
  | { type: "childrenFailed"; parentId: string }
  | { type: "childrenLoaded"; parentId: string; folders: FolderItem[] }
  | { type: "created"; folder: FolderItem }
  | { type: "renamed"; folder: FolderItem }
  | { type: "moved"; folder: FolderItem; oldParentId: string }
  | { type: "deleted"; id: string };

const fresh = (folder: FolderItem): FolderNode => ({ folder, children: null, status: "idle" });

function sortedIds(nodes: Record<string, FolderNode>, ids: string[]): string[] {
  return sortFolders(ids.map((id) => nodes[id].folder)).map((folder) => folder.id);
}

function withChild(nodes: Record<string, FolderNode>, parentId: string, childId: string): Record<string, FolderNode> {
  const parent = nodes[parentId];
  if (!parent) return nodes;
  const children = parent.children === null ? null : sortedIds(nodes, [...parent.children.filter((id) => id !== childId), childId]);
  return { ...nodes, [parentId]: { ...parent, children, folder: { ...parent.folder, has_children: true } } };
}

function withoutChild(nodes: Record<string, FolderNode>, parentId: string, childId: string): Record<string, FolderNode> {
  const parent = nodes[parentId];
  if (!parent) return nodes;
  const children = parent.children === null ? null : parent.children.filter((id) => id !== childId);
  // 읽은 자식 목록이 비면 확실히 비었다. 읽지 않은 부모는 서버가 준 has_children을 그대로 둔다.
  const hasChildren = children === null ? parent.folder.has_children : children.length > 0;
  return { ...nodes, [parentId]: { ...parent, children, folder: { ...parent.folder, has_children: hasChildren } } };
}

function subtreeIds(nodes: Record<string, FolderNode>, id: string): string[] {
  return [id, ...(nodes[id]?.children ?? []).flatMap((child) => subtreeIds(nodes, child))];
}

export function folderStoreReducer(store: FolderStore, action: StoreAction): FolderStore {
  const { nodes } = store;
  switch (action.type) {
    case "reset":
      return emptyStore;
    case "rootLoading":
      return { ...emptyStore };
    case "rootFailed":
      return { ...store, rootStatus: "error" };
    case "rootLoaded": {
      const root = action.folders[0];
      if (!root) return { nodes: {}, rootId: null, rootStatus: "ready" };
      return { nodes: { [root.id]: fresh(root) }, rootId: root.id, rootStatus: "ready" };
    }
    case "childrenLoading":
      return nodes[action.parentId] ? { ...store, nodes: { ...nodes, [action.parentId]: { ...nodes[action.parentId], status: "loading" } } } : store;
    case "childrenFailed":
      return nodes[action.parentId] ? { ...store, nodes: { ...nodes, [action.parentId]: { ...nodes[action.parentId], status: "error" } } } : store;
    case "childrenLoaded": {
      const parent = nodes[action.parentId];
      if (!parent) return store;
      const next = { ...nodes };
      for (const folder of action.folders) {
        // 이미 아는 폴더는 자기 자식 캐시를 지키고 서버가 준 최신 모양만 얹는다.
        next[folder.id] = next[folder.id] ? { ...next[folder.id], folder } : fresh(folder);
      }
      const children = sortedIds(next, action.folders.map((folder) => folder.id));
      next[action.parentId] = { ...parent, children, status: "idle", folder: { ...parent.folder, has_children: children.length > 0 } };
      return { ...store, nodes: next };
    }
    case "created": {
      const next = { ...nodes, [action.folder.id]: fresh(action.folder) };
      return { ...store, nodes: withChild(next, action.folder.parent_id ?? "", action.folder.id) };
    }
    case "renamed": {
      const node = nodes[action.folder.id];
      if (!node) return store;
      const next = { ...nodes, [action.folder.id]: { ...node, folder: action.folder } };
      const parentId = action.folder.parent_id;
      const parent = parentId ? next[parentId] : undefined;
      if (parentId && parent?.children) next[parentId] = { ...parent, children: sortedIds(next, parent.children) };
      return { ...store, nodes: next };
    }
    case "moved": {
      const node = nodes[action.folder.id];
      if (!node) return store;
      let next = { ...nodes, [action.folder.id]: { ...node, folder: action.folder } };
      next = withoutChild(next, action.oldParentId, action.folder.id);
      next = withChild(next, action.folder.parent_id ?? "", action.folder.id);
      return { ...store, nodes: next };
    }
    case "deleted": {
      const node = nodes[action.id];
      if (!node) return store;
      let next = withoutChild(nodes, node.folder.parent_id ?? "", action.id);
      next = { ...next };
      for (const id of subtreeIds(nodes, action.id)) delete next[id];
      return { ...store, nodes: next };
    }
  }
}

export type TreeRow =
  | { kind: "folder"; id: string; parentId: string | null; level: number; setSize: number; posInSet: number; expanded: boolean; hasChildren: boolean; name: string; folder: FolderItem }
  | { kind: "skeleton"; parentId: string; level: number }
  | { kind: "retry"; parentId: string; level: number };

/** 펼친 폴더만 따라 내려가며 보이는 행을 평평하게 만든다(aria-level, aria-setsize, aria-posinset 값 포함). */
export function visibleRows(store: FolderStore, expanded: ReadonlySet<string>): TreeRow[] {
  const rows: TreeRow[] = [];
  const walk = (id: string, level: number, setSize: number, posInSet: number) => {
    const node = store.nodes[id];
    if (!node) return;
    const open = expanded.has(id) && node.folder.has_children;
    rows.push({
      kind: "folder",
      id,
      parentId: node.folder.parent_id,
      level,
      setSize,
      posInSet,
      expanded: open,
      hasChildren: node.folder.has_children,
      name: node.folder.name,
      folder: node.folder,
    });
    if (!open) return;
    const children = node.children ?? [];
    children.forEach((child, index) => walk(child, level + 1, children.length, index + 1));
    if (node.status === "loading") rows.push({ kind: "skeleton", parentId: id, level: level + 1 });
    else if (node.status === "error") rows.push({ kind: "retry", parentId: id, level: level + 1 });
  };
  if (store.rootId) walk(store.rootId, 1, 1, 1);
  return rows;
}
