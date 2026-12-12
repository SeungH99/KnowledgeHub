"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { InlineAlert } from "@/components/ui/inline-alert";
import { copy } from "./copy";
import { FolderPickerDialog } from "./folder-picker";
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

/** 옮길 폴더 고르기(role=dialog, 선택 칸이 있어 alertdialog가 아니다). 창 모양은 질의 화면의 범위 칩과 같이 쓰는 FolderPickerDialog다. 자기 하위와 지금 있는 폴더는 비활성 + 이유. */
export function MoveDialog() {
  const explorer = useExplorer();
  const { dialog, store } = explorer;
  const open = dialog?.kind === "move";
  const folder = open ? store.nodes[dialog.folderId]?.folder : null;
  const sourceId = folder?.id ?? null;
  const insideSource = (id: string) => {
    for (let at: string | null = id; at; at = store.nodes[at]?.folder.parent_id ?? null) if (at === sourceId) return true;
    return false;
  };
  const reason = (id: string) => (insideSource(id) ? copy.move.inside : id === folder?.parent_id ? copy.move.current : undefined);

  return (
    <FolderPickerDialog
      open={Boolean(open && folder)}
      title={copy.move.title(folder?.name ?? "")}
      treeLabel="옮길 폴더"
      confirmLabel={copy.move.confirm}
      cancelLabel={copy.move.cancel}
      store={store}
      ensureChildren={explorer.ensureChildren}
      retryChildren={explorer.retryChildren}
      disabledReason={reason}
      onClose={explorer.closeDialog}
      onConfirm={(target) => explorer.confirmMove(target)}
      failure={open ? dialog.failure : null}
    />
  );
}
