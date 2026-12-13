"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useReducer, useRef, useState, type ReactNode } from "react";
import { useOrg } from "@/components/app-shell/org-shell";
import { ApiError } from "@/lib/api/client";
import { retryHint } from "@/lib/api/failure";
import { WriteIntent } from "@/lib/api/idempotency";
import {
  createDocument,
  createFolder,
  deleteFolder,
  fetchDocuments,
  fetchFolders,
  fetchFormats,
  moveFolder,
  renameFolder,
  type DocumentItem,
  type FolderItem,
  type FormatItem,
} from "@/lib/api/library";
import { findFolderChain } from "@/lib/api/folder-path";
import { runLeaveGuard } from "@/lib/leave-guard";
import { askInFolderPath, documentsPath, editPath } from "@/lib/routes";
import { copy } from "./copy";
import { emptyStore, folderStoreReducer, type FolderStore } from "./folder-store";
import { checkDocumentName, checkFolderName, type NameCheck } from "./tree-model";

// 탐색기(KH-S04) 상태와 동작. 화면 조각(트리, 목록, 대화상자)은 이 컨텍스트만 읽는다.
// 권한은 서버가 요청마다 다시 판정한다. 여기의 can*은 서버가 거절할 동작을 보이지 않게 하는 용도다(세션의 admin_scope, 폴더의 created_by_user_id).

/** stale: 5초 갱신이 실패해 상태를 새로 읽지 못했다(DR29 "상태를 불러오지 못했습니다." + [다시 조회]). */
export type ListState = { status: "loading" } | { status: "error" } | { status: "ready"; documents: DocumentItem[]; stale?: boolean };
export type FocusTarget = { area: "tree" | "list" | "heading"; id: string; nonce: number };
export type Draft = { kind: "folder" } | { kind: "document"; format: FormatItem };
/** 열린 대화상자. opener는 행동을 시작한 곳(트리 행 또는 목록)이다. */
export type DialogState =
  | { kind: "delete"; folderId: string; failure: string | null }
  | { kind: "refused"; folderId: string; folders: number; documents: number }
  | { kind: "move"; folderId: string; failure: string | null };

export type FieldResult = string | null;

type ExplorerApi = {
  orgId: string;
  isAdmin: boolean;
  store: FolderStore;
  rootId: string | null;
  currentId: string | null;
  current: FolderItem | null;
  parentId: string | null;
  expanded: ReadonlySet<string>;
  formats: FormatItem[];
  list: ListState;
  focusTarget: FocusTarget | null;
  announcement: string;
  failure: string | null;
  dialog: DialogState | null;
  draft: Draft | null;
  renaming: { id: string; area: "tree" | "list" } | null;
  // 권한(보이기 판정)
  canCreate: boolean;
  canRename: (folder: FolderItem) => boolean;
  canMoveOrDelete: (folder: FolderItem) => boolean;
  // 읽기
  openFolder: (id: string) => void;
  toggle: (id: string, open: boolean) => void;
  retryRoot: () => void;
  retryChildren: (id: string) => void;
  retryList: () => void;
  /** 목록을 골격 없이 다시 읽는다(5초 갱신, 올리기 뒤). 실패하면 보이던 목록을 두고 stale로 표시한다. */
  refreshList: () => Promise<void>;
  /** 폴더의 자식 폴더를 다시 읽는다(올리기가 폴더를 만든 뒤). 현재 폴더면 목록도 다시 읽는다. */
  reloadFolder: (id: string) => Promise<void>;
  ensureChildren: (id: string) => void;
  askIn: (id: string) => void;
  /** 트리가 지금 화면에 보이는가를 틀이 알린다. 안 보이면 확정 뒤 포커스를 트리 대신 제목으로 보낸다. */
  setTreeVisible: (visible: boolean) => void;
  focusRow: (area: FocusTarget["area"], id: string) => void;
  // 쓰기
  startDraft: (draft: Draft) => void;
  cancelDraft: () => void;
  submitDraft: (raw: string) => Promise<FieldResult>;
  startRename: (id: string, area: "tree" | "list") => void;
  cancelRename: () => void;
  submitRename: (id: string, raw: string) => Promise<FieldResult>;
  openDialog: (dialog: DialogState) => void;
  closeDialog: () => void;
  confirmDelete: () => Promise<void>;
  confirmMove: (targetId: string) => Promise<void>;
  announce: (text: string) => void;
};

const ExplorerContext = createContext<ExplorerApi | null>(null);

export function useExplorer(): ExplorerApi {
  const value = useContext(ExplorerContext);
  if (!value) throw new Error("useExplorer는 ExplorerProvider 안에서만 쓸 수 있습니다.");
  return value;
}

/** 서버 거절을 입력 칸 아래 한 줄로: 이름 충돌은 전용 문구, 그 밖은 작업 실패 줄 + 복구 줄. */
/** 같은 대화상자(종류와 폴더)가 아직 열려 있는가. 늦게 온 답이 닫힌 대화상자를 되살리지 않게 한다. */
function sameDialog(open: DialogState | null, started: DialogState): boolean {
  return open !== null && open.kind === started.kind && open.folderId === started.folderId;
}

function fieldMessage(error: unknown, failedLine: string): string {
  if (error instanceof ApiError && error.code === "FOLDER_NAME_CONFLICT") return copy.nameConflict;
  if (error instanceof ApiError && (error.status === 403 || error.code === "ROLE_REQUIRED")) return copy.forbiddenAction;
  return `${failedLine}\n${retryHint(error)}`;
}

/**
 * editor가 켜지면 편집기(KH-S09)의 트리 칸이다: 폴더를 고르면 탐색기의 그 폴더로 가고(편집기는 목록이 없다), 새로 만들기·올리기는 두지 않는다.
 */
export function ExplorerProvider({ children, editor = false }: { children: ReactNode; editor?: boolean }) {
  const { org, session } = useOrg();
  const router = useRouter();
  const searchParams = useSearchParams();
  const folderParam = searchParams.get("folder");
  // 편집기를 닫고 돌아오면 그 문서의 행에 포커스를 둔다(세부 확정 18).
  const rowParam = searchParams.get("row");
  const orgId = org.id;
  const [store, dispatch] = useReducer(folderStoreReducer, emptyStore);
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [formats, setFormats] = useState<FormatItem[]>([]);
  const [list, setList] = useState<ListState>({ status: "loading" });
  const [focusTarget, setFocusTarget] = useState<FocusTarget | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [failure, setFailure] = useState<string | null>(null);
  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; area: "tree" | "list" } | null>(null);
  const nonce = useRef(0);
  const intents = useRef({ create: new WriteIntent(), rename: new WriteIntent(), move: new WriteIntent(), remove: new WriteIntent(), document: new WriteIntent() });
  const currentRef = useRef<string | null>(null);
  currentRef.current = currentId;
  const treeVisible = useRef(true);
  const renamingRef = useRef(renaming);
  renamingRef.current = renaming;
  const storeRef = useRef(store);
  storeRef.current = store;
  const loading = useRef(new Set<string>());
  const generation = useRef(0);

  const isAdmin = org.role === "ADMIN";
  const scope = org.admin_scope ?? null;
  const rootId = store.rootId;

  const focusRow = useCallback((area: FocusTarget["area"], id: string) => {
    nonce.current += 1;
    setFocusTarget({ area, id, nonce: nonce.current });
  }, []);
  const announce = useCallback((text: string) => setAnnouncement(text), []);

  // 조직이 바뀌면 이전 조직의 것을 모두 버리고 늦게 온 응답을 무시한다(공통 규칙).
  useEffect(() => {
    generation.current += 1;
    loading.current.clear();
    dispatch({ type: "reset" });
    setExpanded(new Set());
    setCurrentId(null);
    setList({ status: "loading" });
    setDialog(null);
    setDraft(null);
    setRenaming(null);
    setFailure(null);
    void loadRoot();
    fetchFormats(orgId).then(setFormats, () => setFormats([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId]);

  // 주소의 ?folder=가 있으면(문서 상세의 "← 문서 목록") 루트에서 내려가며 그 폴더를 찾아 연다. 찾지 못하면 루트에 머문다. 파라미터는 한 번 쓰고 지운다.
  useEffect(() => {
    if (!folderParam || store.rootStatus !== "ready" || !store.rootId) return;
    const mine = generation.current;
    const controller = new AbortController();
    const done = () => {
      if (mine !== generation.current) return;
      router.replace(documentsPath(orgId));
      // 문서 상세에서 돌아오거나 문서를 지운 뒤에는 포커스를 폴더 이름 제목에 둔다(DR28). 편집기에서 닫고 돌아오면 그 문서의 행이다.
      if (rowParam) focusRow("list", rowParam);
      else focusRow("heading", "title");
    };
    (async () => {
      const found = await findFolderChain(orgId, folderParam, controller.signal);
      // 취소된 찾기(효과 정리, StrictMode, 화면 이탈)는 끝난 것이 아니다. 파라미터를 지우지 않고 다음 실행에 맡긴다.
      if (controller.signal.aborted || mine !== generation.current) return;
      if (found) {
        for (const [parentId, folders] of found.childrenByParent) dispatch({ type: "childrenLoaded", parentId, folders });
        // 기억에서 답한 사슬은 형제 목록을 들고 있지 않다. 사슬을 따라 위에서 아래로 자식 폴더만 읽는다(깊이만큼의 요청).
        for (const ancestor of found.chain.slice(0, -1)) {
          if (found.childrenByParent.has(ancestor.id)) continue;
          const folders = await fetchFolders(orgId, ancestor.id, controller.signal);
          if (controller.signal.aborted || mine !== generation.current) return;
          dispatch({ type: "childrenLoaded", parentId: ancestor.id, folders });
        }
        setExpanded((previous) => new Set([...previous, ...found.chain.map((folder) => folder.id)]));
        setCurrentId(found.chain[found.chain.length - 1].id);
      }
      done();
    })().catch(() => {
      if (!controller.signal.aborted) done();
    });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [folderParam, store.rootStatus, store.rootId, orgId]);

  async function loadRoot() {
    const mine = generation.current;
    dispatch({ type: "rootLoading" });
    try {
      const folders = await fetchFolders(orgId, null);
      if (mine !== generation.current) return;
      dispatch({ type: "rootLoaded", folders });
      if (folders[0]) {
        setExpanded(new Set([folders[0].id]));
        setCurrentId(folders[0].id);
      } else {
        setList({ status: "ready", documents: [] });
      }
    } catch {
      if (mine === generation.current) dispatch({ type: "rootFailed" });
    }
  }

  const ensureChildren = useCallback(
    async (id: string) => {
      const node = storeRef.current.nodes[id];
      if (!node || node.children !== null || loading.current.has(id)) return;
      const mine = generation.current;
      loading.current.add(id);
      dispatch({ type: "childrenLoading", parentId: id });
      try {
        const folders = await fetchFolders(orgId, id);
        if (mine === generation.current) dispatch({ type: "childrenLoaded", parentId: id, folders });
      } catch {
        if (mine === generation.current) dispatch({ type: "childrenFailed", parentId: id });
      } finally {
        loading.current.delete(id);
      }
    },
    [orgId],
  );

  // 현재 폴더가 바뀌면 그 폴더의 자식 폴더와 문서를 읽어 목록을 채운다. 트리가 성공하고 목록만 실패할 수 있다(DR40).
  const [listNonce, setListNonce] = useState(0);
  useEffect(() => {
    if (!currentId) return;
    const mine = generation.current;
    const controller = new AbortController();
    setList({ status: "loading" });
    void ensureChildren(currentId);
    fetchDocuments(orgId, currentId, controller.signal).then(
      (documents) => mine === generation.current && setList({ status: "ready", documents }),
      () => mine === generation.current && !controller.signal.aborted && setList({ status: "error" }),
    );
    return () => controller.abort();
  }, [currentId, orgId, ensureChildren, listNonce]);

  const refreshList = useCallback(async () => {
    const id = currentRef.current;
    if (!id) return;
    const mine = generation.current;
    try {
      const documents = await fetchDocuments(orgId, id);
      if (mine === generation.current && currentRef.current === id) setList({ status: "ready", documents });
    } catch {
      if (mine === generation.current && currentRef.current === id) setList((previous) => (previous.status === "ready" ? { ...previous, stale: true } : previous));
    }
  }, [orgId]);

  const reloadFolder = useCallback(
    async (id: string) => {
      const mine = generation.current;
      try {
        const folders = await fetchFolders(orgId, id);
        if (mine === generation.current && storeRef.current.nodes[id]) dispatch({ type: "childrenLoaded", parentId: id, folders });
      } catch {
        // 트리는 그대로 둔다. 사용자가 폴더를 펼치거나 다시 시도하면 다시 읽는다.
      }
      if (currentRef.current === id) await refreshList();
    },
    [orgId, refreshList],
  );

  // 트리 행으로 보낸다. 트리가 화면에 없으면(768~1279의 닫힌 서랍, 접은 트리) 닫힌 곳으로 포커스가 사라지므로 제목으로 보낸다.
  function focusTreeRow(id: string) {
    if (treeVisible.current) focusRow("tree", id);
    else focusRow("heading", "title");
  }

  const current = currentId ? (store.nodes[currentId]?.folder ?? null) : null;
  const folderOf = (id: string) => storeRef.current.nodes[id]?.folder ?? null;

  const canCreate = isAdmin && scope !== null && !editor;
  const canRename = useCallback(
    (folder: FolderItem) => canCreate && folder.parent_id !== null && (scope === "ORG_ALL" || folder.created_by_user_id === session.user_id),
    [canCreate, scope, session.user_id],
  );
  const canMoveOrDelete = useCallback((folder: FolderItem) => isAdmin && scope === "ORG_ALL" && folder.parent_id !== null, [isAdmin, scope]);

  const toggle = useCallback(
    (id: string, open: boolean) => {
      setExpanded((previous) => {
        const next = new Set(previous);
        if (open) next.add(id);
        else next.delete(id);
        return next;
      });
      if (open) void ensureChildren(id);
    },
    [ensureChildren],
  );

  const openFolder = useCallback(
    (id: string) => {
      if (editor) {
        // 편집기의 트리: 저장되지 않은 변경이 있으면 편집기가 먼저 임시 저장을 비우고 안 되면 묻는다(링크와 같은 규칙).
        const href = `${documentsPath(orgId)}?folder=${id}`;
        const go = () => router.push(href);
        if (!runLeaveGuard(href, go)) go();
        return;
      }
      setCurrentId(id);
      setDraft(null);
      setRenaming(null);
      setFailure(null);
      const name = folderOf(id)?.name;
      if (name) setAnnouncement(copy.announce.opened(name));
    },
    [editor, router, orgId],
  );

  function describe(error: unknown, line: string) {
    if (error instanceof ApiError && error.status === 403) return copy.forbiddenAction;
    return `${line}\n${retryHint(error)}`;
  }

  // ---- 새로 만들기(인라인 이름) ----
  const startDraft = useCallback((next: Draft) => {
    setRenaming(null);
    setFailure(null);
    setDraft(next);
  }, []);
  const cancelDraft = useCallback(() => {
    setDraft(null);
    // [새로 만들기] 단추는 트리 칸에 있다. 칸이 닫혀 있으면(서랍) 제목으로 돌아간다.
    focusRow("heading", treeVisible.current ? "new-menu" : "title");
  }, [focusRow]);

  async function submitDraft(raw: string): Promise<FieldResult> {
    if (!draft || !currentId) return null;
    if (draft.kind === "folder") {
      const check = checkFolderName(raw);
      if (!check.ok) return check.message;
      try {
        const folder = await intents.current.create.run(`${currentId}\n${check.value}`, (key) => createFolder(orgId, currentId, check.value, key));
        dispatch({ type: "created", folder });
        setAnnouncement(copy.announce.created(folder.name));
        // 답을 기다리는 사이 다른 폴더로 옮겨 갔으면 그 폴더의 화면과 포커스를 건드리지 않는다.
        if (currentRef.current === currentId) {
          setDraft(null);
          focusRow("list", folder.id);
        }
        return null;
      } catch (error) {
        return fieldMessage(error, copy.failed.createFolder);
      }
    }
    const check: NameCheck<{ format: string }> = checkDocumentName(raw, formats);
    if (!check.ok) return check.message;
    try {
      const document = await intents.current.document.run(`${currentId}\n${check.value}\n${check.format}`, (key) =>
        createDocument(orgId, currentId, check.value, check.format, key),
      );
      setAnnouncement(copy.announce.documentCreated(document.title));
      // 이름을 확정하면 "저장 전" 행을 만들고 편집기를 연다(DR38).
      router.push(editPath(orgId, document.id));
      if (currentRef.current === currentId) {
        setList((previous) => (previous.status === "ready" ? { status: "ready", documents: [...previous.documents, document] } : previous));
        setDraft(null);
        focusRow("list", document.id);
      }
      return null;
    } catch (error) {
      return fieldMessage(error, copy.failed.createDocument);
    }
  }

  // ---- 이름 바꾸기 ----
  const startRename = useCallback((id: string, area: "tree" | "list") => {
    setDraft(null);
    setRenaming({ id, area });
  }, []);
  const cancelRename = useCallback(() => {
    const previous = renamingRef.current;
    setRenaming(null);
    if (previous) focusRow(previous.area, previous.id);
  }, [focusRow]);

  async function submitRename(id: string, raw: string): Promise<FieldResult> {
    const check = checkFolderName(raw);
    if (!check.ok) return check.message;
    const area = renaming?.area ?? "tree";
    try {
      const folder = await intents.current.rename.run(`${id}\n${check.value}`, (key) => renameFolder(orgId, id, check.value, key));
      dispatch({ type: "renamed", folder });
      setRenaming(null);
      setAnnouncement(copy.announce.renamed(folder.name));
      focusRow(area, id);
      return null;
    } catch (error) {
      return fieldMessage(error, copy.failed.rename);
    }
  }

  // ---- 대화상자 ----
  const openDialog = useCallback((next: DialogState) => setDialog(next), []);
  const closeDialog = useCallback(() => setDialog(null), []);

  async function confirmDelete() {
    if (!dialog || dialog.kind !== "delete") return;
    const folder = folderOf(dialog.folderId);
    if (!folder) return;
    try {
      await intents.current.remove.run(folder.id, (key) => deleteFolder(orgId, folder.id, key));
    } catch (error) {
      // 답이 오기 전에 사용자가 대화상자를 닫았으면 되살리지 않는다.
      if (error instanceof ApiError && error.code === "FOLDER_NOT_EMPTY") {
        const folders = Number(error.problem.child_folder_count) || 0;
        const documents = Number(error.problem.document_count) || 0;
        setDialog((open) => (sameDialog(open, dialog) ? { kind: "refused", folderId: folder.id, folders, documents } : open));
        return;
      }
      setDialog((open) => (sameDialog(open, dialog) ? { ...dialog, failure: describe(error, copy.failed.remove) } : open));
      return;
    }
    const parentId = folder.parent_id;
    dispatch({ type: "deleted", id: folder.id });
    setDialog((open) => (sameDialog(open, dialog) ? null : open));
    setAnnouncement(copy.announce.removed(folder.name));
    if (currentId === folder.id && parentId) setCurrentId(parentId);
    else if (currentId) setListNonce((value) => value + 1);
    if (parentId) focusTreeRow(parentId);
  }

  async function confirmMove(targetId: string) {
    if (!dialog || dialog.kind !== "move") return;
    const folder = folderOf(dialog.folderId);
    if (!folder || !folder.parent_id) return;
    const oldParentId = folder.parent_id;
    try {
      const moved = await intents.current.move.run(`${folder.id}\n${targetId}`, (key) => moveFolder(orgId, folder.id, targetId, key));
      dispatch({ type: "moved", folder: moved, oldParentId });
    } catch (error) {
      setDialog((open) => (sameDialog(open, dialog) ? { ...dialog, failure: fieldMessage(error, copy.failed.move) } : open));
      return;
    }
    setDialog((open) => (sameDialog(open, dialog) ? null : open));
    // 옮긴 폴더가 트리에서 보이도록 새 부모까지 펼친다(읽지 않은 부모는 펼치면서 읽는다).
    const chain: string[] = [];
    for (let at: string | null = targetId; at; at = folderOf(at)?.parent_id ?? null) chain.push(at);
    setExpanded((previous) => new Set([...previous, ...chain]));
    for (const id of chain) void ensureChildren(id);
    setAnnouncement(copy.announce.moved(folder.name, folderOf(targetId)?.name ?? ""));
    setListNonce((value) => value + 1);
    focusTreeRow(folder.id);
  }

  const api: ExplorerApi = {
    orgId,
    isAdmin,
    store,
    rootId,
    currentId,
    current,
    parentId: current?.parent_id ?? null,
    expanded,
    formats,
    list,
    focusTarget,
    announcement,
    failure,
    dialog,
    draft,
    renaming,
    canCreate,
    canRename,
    canMoveOrDelete,
    openFolder,
    toggle,
    retryRoot: () => void loadRoot(),
    retryChildren: (id) => void ensureChildren(id),
    retryList: () => setListNonce((value) => value + 1),
    refreshList,
    reloadFolder,
    ensureChildren: (id) => void ensureChildren(id),
    askIn: (id) => router.push(askInFolderPath(orgId, id)),
    setTreeVisible: (visible) => {
      treeVisible.current = visible;
    },
    focusRow,
    startDraft,
    cancelDraft,
    submitDraft,
    startRename,
    cancelRename,
    submitRename,
    openDialog,
    closeDialog,
    confirmDelete,
    confirmMove,
    announce,
  };
  return <ExplorerContext.Provider value={api}>{children}</ExplorerContext.Provider>;
}
