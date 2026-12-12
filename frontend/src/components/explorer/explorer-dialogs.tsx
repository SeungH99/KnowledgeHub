"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { InlineAlert } from "@/components/ui/inline-alert";
import { copy } from "./copy";
import { visibleRows } from "./folder-store";
import { FolderTree } from "./folder-tree";
import { useExplorer } from "./use-explorer";

/** 폴더 지우기 확인(alertdialog, 열면 제목에 포커스, Esc와 [취소]로 닫는다). */
export function DeleteDialog() {
  const explorer = useExplorer();
  const { dialog } = explorer;
  const [busy, setBusy] = useState(false);
  const open = dialog?.kind === "delete";
  const folder = open ? explorer.store.nodes[dialog.folderId]?.folder : null;
  return (
    <Dialog
      open={Boolean(open && folder)}
      onClose={explorer.closeDialog}
      title={copy.deleteConfirm.title(folder?.name ?? "")}
      actions={
        <>
          <Button variant="secondary" onClick={explorer.closeDialog}>
            {copy.deleteConfirm.cancel}
          </Button>
          <Button
            variant="danger"
            busy={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await explorer.confirmDelete();
              } finally {
                setBusy(false);
              }
            }}
          >
            {copy.deleteConfirm.confirm}
          </Button>
        </>
      }
    >
      <p className="m-0">{copy.deleteConfirm.body}</p>
      {open && dialog.failure ? (
        <div className="mt-space-md">
          <InlineAlert variant="danger" title={dialog.failure.split("\n")[0]}>
            {dialog.failure.split("\n")[1]}
          </InlineAlert>
        </div>
      ) : null}
    </Dialog>
  );
}

/** FOLDER_NOT_EMPTY 안내(alertdialog, [확인] 하나). 서버가 준 수만 말한다(0인 쪽은 뺀다). */
export function RefusalDialog() {
  const explorer = useExplorer();
  const { dialog } = explorer;
  const open = dialog?.kind === "refused";
  return (
    <Dialog open={open} onClose={explorer.closeDialog} title={copy.deleteRefused.title} actions={<Button onClick={explorer.closeDialog}>{copy.deleteRefused.ok}</Button>}>
      {open ? <p className="m-0">{copy.deleteRefused.body(dialog.folders, dialog.documents)}</p> : null}
    </Dialog>
  );
}

/** 옮길 폴더 고르기(role=dialog, 선택 칸이 있어 alertdialog가 아니다). 자기 하위와 지금 있는 폴더는 비활성 + 이유. */
export function MoveDialog() {
  const explorer = useExplorer();
  const { dialog, store } = explorer;
  const open = dialog?.kind === "move";
  const folder = open ? store.nodes[dialog.folderId]?.folder : null;
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set(store.rootId ? [store.rootId] : []));
  const [target, setTarget] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const wasOpen = useRef(false);
  if (open !== wasOpen.current) {
    wasOpen.current = open;
    if (open) {
      setTarget(null);
      setExpanded(new Set(store.rootId ? [store.rootId] : []));
    }
  }
  const sourceId = folder?.id ?? null;
  const insideSource = (id: string) => {
    for (let at: string | null = id; at; at = store.nodes[at]?.folder.parent_id ?? null) if (at === sourceId) return true;
    return false;
  };
  const reason = (id: string) => (insideSource(id) ? copy.move.inside : id === folder?.parent_id ? copy.move.current : undefined);

  return (
    <Dialog
      open={Boolean(open && folder)}
      role="dialog"
      onClose={explorer.closeDialog}
      title={copy.move.title(folder?.name ?? "")}
      actions={
        <>
          <Button variant="secondary" onClick={explorer.closeDialog}>
            {copy.move.cancel}
          </Button>
          <Button
            busy={busy}
            disabled={!target}
            onClick={async () => {
              if (!target) return;
              setBusy(true);
              try {
                await explorer.confirmMove(target);
              } finally {
                setBusy(false);
              }
            }}
          >
            {copy.move.confirm}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-space-md">
        {open && dialog.failure ? (
          <InlineAlert variant="danger" title={dialog.failure.split("\n")[0]}>
            {dialog.failure.split("\n")[1]}
          </InlineAlert>
        ) : null}
        <div className="max-h-72 overflow-y-auto rounded-md border border-border p-1">
          <FolderTree
            label="옮길 폴더"
            rows={visibleRows(store, expanded)}
            selectedId={target}
            expanded={expanded}
            onToggle={(id, next) => {
              setExpanded((previous) => {
                const copyOf = new Set(previous);
                if (next) copyOf.add(id);
                else copyOf.delete(id);
                return copyOf;
              });
              if (next) explorer.ensureChildren(id);
            }}
            onSelect={setTarget}
            onRetry={explorer.retryChildren}
            disabledReason={reason}
          />
        </div>
      </div>
    </Dialog>
  );
}
