"use client";

import { useCallback, useEffect, useReducer, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { InlineAlert } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import { fetchFolders } from "@/lib/api/library";
import { copy } from "./copy";
import { emptyStore, folderStoreReducer, visibleRows, type FolderStore } from "./folder-store";
import { FolderTree } from "./folder-tree";

// 폴더 고르기 창(옮기기 대화상자 모양, 화면정의서 DR49, DR42 세부 확정 3). 탐색기의 [옮기기...]와 질의 화면의 범위 칩이 같은 창을 쓴다.
// 창 자체는 폴더 저장소(folder-store.ts)를 받아 그리기만 하고, 질의 화면처럼 탐색기 밖에서는 useFolderPickerStore가 저장소를 채운다.

/** 탐색기 밖에서 쓰는 폴더 저장소. 창이 처음 열릴 때 조직 루트 폴더와 그 자식을 읽고, 폴더를 펼칠 때 자식을 읽는다. 서버가 준 폴더만 담는다. */
export function useFolderPickerStore(orgId: string, active: boolean, account = "") {
  // 폴더 가시성은 사용자마다 다르다. 같은 조직 안에서 계정이 바뀌면(체험 계정 전환, 다른 사용자로 로그인) 앞 계정의 폴더 이름을 버린다.
  const cacheKey = `${orgId}:${account}`;
  const [store, dispatch] = useReducer(folderStoreReducer, emptyStore);
  const storeRef = useRef(store);
  storeRef.current = store;
  const generation = useRef(0);
  const loadedKey = useRef<string | null>(null);
  const loading = useRef(new Set<string>());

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

  const loadRoot = useCallback(async () => {
    const mine = (generation.current += 1);
    loadedKey.current = cacheKey;
    loading.current.clear();
    dispatch({ type: "rootLoading" });
    try {
      const folders = await fetchFolders(orgId, null);
      if (mine !== generation.current) return;
      dispatch({ type: "rootLoaded", folders });
      if (folders[0]) {
        storeRef.current = folderStoreReducer(storeRef.current, { type: "rootLoaded", folders });
        void ensureChildren(folders[0].id);
      }
    } catch {
      if (mine === generation.current) {
        loadedKey.current = null; // 다음에 열 때 다시 읽는다
        dispatch({ type: "rootFailed" });
      }
    }
  }, [orgId, cacheKey, ensureChildren]);

  useEffect(() => {
    if (active && loadedKey.current !== cacheKey) void loadRoot();
  }, [active, cacheKey, loadRoot]);

  // 조직이나 계정이 바뀌면 이전 폴더를 모두 버리고 늦게 도착한 응답을 무시한다.
  useEffect(
    () => () => {
      generation.current += 1;
      loadedKey.current = null;
      dispatch({ type: "reset" });
    },
    [cacheKey],
  );

  return { store, ensureChildren: (id: string) => void ensureChildren(id), retryChildren: (id: string) => void ensureChildren(id), retryRoot: () => void loadRoot() };
}

type Props = {
  open: boolean;
  title: string;
  treeLabel: string;
  confirmLabel: string;
  cancelLabel: string;
  store: FolderStore;
  ensureChildren: (id: string) => void;
  retryChildren: (id: string) => void;
  retryRoot?: () => void;
  /** 고를 수 없는 폴더의 이유. 있으면 그 행은 비활성이고 이유를 보인다. */
  disabledReason?: (id: string) => string | undefined;
  onClose: () => void;
  onConfirm: (folderId: string) => void | Promise<void>;
  /** 확정이 실패했을 때 "첫 줄\n둘째 줄". */
  failure?: string | null;
  /** 트리 위에 둘 안내(옮기기: 문서의 열람 범위는 바뀌지 않습니다). */
  note?: ReactNode;
};

export function FolderPickerDialog({ open, title, treeLabel, confirmLabel, cancelLabel, store, ensureChildren, retryChildren, retryRoot, disabledReason, onClose, onConfirm, failure, note }: Props) {
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [target, setTarget] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const wasOpen = useRef(false);

  // 열릴 때마다 고른 폴더를 비우고 루트만 펼친 모습으로 시작한다.
  if (open !== wasOpen.current) {
    wasOpen.current = open;
    if (open) {
      setTarget(null);
      setExpanded(new Set(store.rootId ? [store.rootId] : []));
    }
  }
  // 루트가 늦게 도착하면(질의 화면에서 처음 연 경우) 그때 루트를 펼친다.
  const rootId = store.rootId;
  useEffect(() => {
    if (open && rootId) setExpanded((previous) => (previous.size === 0 ? new Set([rootId]) : previous));
  }, [open, rootId]);

  return (
    <Dialog
      open={open}
      role="dialog"
      onClose={onClose}
      title={title}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>
            {cancelLabel}
          </Button>
          <Button
            busy={busy}
            disabled={!target}
            onClick={async () => {
              if (!target) return;
              setBusy(true);
              try {
                await onConfirm(target);
              } finally {
                setBusy(false);
              }
            }}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-space-md">
        {note}
        {failure ? (
          <InlineAlert variant="danger" title={failure.split("\n")[0]}>
            {failure.split("\n")[1]}
          </InlineAlert>
        ) : null}
        <div className="max-h-72 overflow-y-auto rounded-md border border-border p-1">
          {store.rootStatus === "loading" ? (
            <div aria-busy="true" aria-label={copy.loadingTree} className="flex flex-col gap-3 p-2">
              <Skeleton className="w-3/5" />
              <Skeleton className="w-2/5" />
              <Skeleton className="w-1/2" />
            </div>
          ) : null}
          {store.rootStatus === "error" ? (
            <div className="flex flex-col items-start gap-space-sm p-2">
              <p className="m-0 text-text-secondary">{copy.treeFailed}</p>
              {retryRoot ? (
                <Button variant="secondary" onClick={retryRoot}>
                  {copy.retry}
                </Button>
              ) : null}
            </div>
          ) : null}
          {store.rootStatus === "ready" ? (
            <FolderTree
              label={treeLabel}
              rows={visibleRows(store, expanded)}
              selectedId={target}
              expanded={expanded}
              onToggle={(id, next) => {
                setExpanded((previous) => {
                  const updated = new Set(previous);
                  if (next) updated.add(id);
                  else updated.delete(id);
                  return updated;
                });
                if (next) ensureChildren(id);
              }}
              onSelect={setTarget}
              onRetry={retryChildren}
              disabledReason={disabledReason}
            />
          ) : null}
        </div>
      </div>
    </Dialog>
  );
}
