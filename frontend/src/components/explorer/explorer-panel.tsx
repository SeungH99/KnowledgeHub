"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { FormatIcon, Icon, type FormatIconKey, FORMAT_ICON_NAMES } from "@/components/ui/icon";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { CREATABLE_GRADES, EDIT_GRADE_LINE, copy } from "./copy";
import { visibleRows } from "./folder-store";
import { useFolderMenu } from "./folder-menu";
import { FolderTree } from "./folder-tree";
import { InlineName } from "./inline-name";
import { Menu, type MenuItem } from "./row-menu";
import { UploadMenu } from "@/components/upload/upload-menu";
import { uploadCopy } from "@/components/upload/copy";
import { trayView } from "@/components/upload/tray-state";
import { UploadTray } from "@/components/upload/upload-tray";
import { useUploads } from "@/components/upload/use-uploads";
import { useExplorer } from "./use-explorer";

type PanelProps = {
  /** 폴더를 고른 뒤(서랍을 닫는다). */
  onChoose?: () => void;
  /** 새 이름 칸을 열기 전(서랍을 닫는다). */
  onDraft?: () => void;
  /** 접기 단추(1280px 이상). 없으면 단추를 그리지 않는다. */
  onCollapse?: () => void;
  /** 서랍 안이면 닫기 단추. */
  onClose?: () => void;
  /** 768 미만 메뉴 서랍: 트레이를 접힌 한 줄로 둔다(세부 확정 16). */
  compactTray?: boolean;
};

/** 트리 머리의 [새로 만들기 ▾]: 폴더 + 형식별 항목(편집 등급 한 줄, 형식 표에서 편집기가 있는 것만). */
function NewMenu({ onDraft }: { onDraft?: () => void }) {
  const explorer = useExplorer();
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const target = explorer.focusTarget;
  const applied = useRef(0);
  useEffect(() => {
    if (!target || target.id !== "new-menu" || applied.current === target.nonce) return;
    applied.current = target.nonce;
    button.current?.focus();
  });
  const creatable = explorer.formats.filter((item) => CREATABLE_GRADES.includes(item.edit_grade));
  const items: MenuItem[] = [
    { id: "folder", label: copy.defaultFolderName.replace("새 ", ""), icon: <Icon name="folder" /> },
    ...creatable.map((item) => ({
      id: item.format,
      label: item.label,
      description: EDIT_GRADE_LINE[item.edit_grade],
      icon: <FormatIcon format={((FORMAT_ICON_NAMES as string[]).includes(item.format) ? item.format : "txt") as FormatIconKey} />,
    })),
  ];
  return (
    <div className="relative">
      <Button ref={button} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((value) => !value)} data-focus-id="new-menu">
        <Icon name="plus" />
        {copy.newMenu}
        <Icon name="chevron-down" />
      </Button>
      {open ? (
        <Menu
          label={copy.newMenu}
          items={items}
          onSelect={(id) => {
            onDraft?.();
            explorer.startDraft(id === "folder" ? { kind: "folder" } : { kind: "document", format: creatable.find((item) => item.format === id)! });
          }}
          onClose={(reason) => {
            setOpen(false);
            if (reason === "escape" || reason === "tab") button.current?.focus();
          }}
          className="absolute top-full left-0 mt-1"
          trigger={button.current}
        />
      ) : null}
    </div>
  );
}

/** 트리 칸의 내용(DR31): 머리([새로 만들기], [올리기], 접기), 폴더 트리(골격, 제자리 오류 포함). 칸 폭과 서랍은 감싸는 쪽이 정한다. */
export function ExplorerPanel({ onChoose, onDraft, onCollapse, onClose, compactTray = false }: PanelProps) {
  const explorer = useExplorer();
  const menu = useFolderMenu();
  const { store, expanded } = explorer;
  const rows = visibleRows(store, expanded);
  const target = explorer.focusTarget;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-nowrap items-center gap-space-xs border-b border-border p-space-sm">
        {explorer.canCreate ? (
          <>
            <NewMenu onDraft={onDraft} />
            <UploadMenu variant="icon" onPicked={onDraft} />
          </>
        ) : null}
        <span className="ml-auto flex gap-space-xs">
          {onCollapse ? (
            <Button variant="ghost" size="icon" aria-label={copy.collapseTree} onClick={onCollapse}>
              <Icon name="panel-left-close" />
            </Button>
          ) : null}
          {onClose ? (
            <Button variant="ghost" size="icon" aria-label={copy.closeTree} onClick={onClose}>
              <Icon name="x" />
            </Button>
          ) : null}
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-space-sm">
        {store.rootStatus === "loading" ? (
          <div className="flex flex-col gap-space-md p-space-sm" aria-hidden="true">
            {Array.from({ length: 5 }, (_, index) => (
              <div key={index} data-testid="tree-skeleton">
                <Skeleton className="h-4 w-full" />
              </div>
            ))}
          </div>
        ) : store.rootStatus === "error" ? (
          <div className="flex flex-col items-start gap-space-md p-space-sm">
            <p role="alert" className="m-0 text-danger-text">
              {copy.treeFailed}
            </p>
            <Button variant="secondary" onClick={explorer.retryRoot}>
              {copy.retry}
            </Button>
          </div>
        ) : store.rootId === null ? null : (
          <FolderTree
            label={copy.treeLabel}
            rows={rows}
            selectedId={explorer.currentId}
            expanded={expanded}
            onToggle={explorer.toggle}
            onSelect={(id) => {
              explorer.openFolder(id);
              onChoose?.();
            }}
            onRetry={explorer.retryChildren}
            canRename={(id) => Boolean(store.nodes[id] && explorer.canRename(store.nodes[id].folder))}
            onRenameRequest={(id) => explorer.startRename(id, "tree")}
            renamingId={explorer.renaming?.area === "tree" ? explorer.renaming.id : null}
            renderRename={(row) => (
              <InlineName
                label={copy.renameFieldLabel(row.name)}
                initial={row.name}
                onSubmit={(value) => explorer.submitRename(row.id, value)}
                onCancel={explorer.cancelRename}
              />
            )}
            menuItems={(id) => menu.items(store.nodes[id]?.folder)}
            onMenuSelect={(id, itemId) => {
              menu.run(id, itemId, "tree");
              if (itemId === "open" || itemId === "ask") onChoose?.();
            }}
            focusRequest={target && target.area === "tree" ? { id: target.id, nonce: target.nonce } : null}
          />
        )}
      </div>
      <UploadTray compact={compactTray} />
    </div>
  );
}

/** 접힌 트리 칸(768~1279 항상, 1280 이상에서 접었을 때): 폴더 단추 하나. */
export function CollapsedTree({ onOpen, expandLabel, className }: { onOpen: () => void; expandLabel: string; className?: string }) {
  const uploads = useUploads();
  // 접힌 상태의 올리기 진행은 폴더 단추 아래 "7/12"(DR47). 진행 중인 묶음의 합이다.
  const running = uploads.batches.filter((batch) => batch.rows.some((row) => row.send === "queued" || row.send === "sending" || row.stage === "QUEUED" || row.stage === "RUNNING"));
  const count = running.reduce((sum, batch) => sum + trayView(batch).count, 0);
  const total = running.reduce((sum, batch) => sum + batch.total, 0);
  return (
    <div className={cn("flex flex-col items-center py-space-md", className)}>
      <Button variant="ghost" size="icon" aria-label={expandLabel} aria-haspopup="dialog" onClick={onOpen}>
        <Icon name="folder" />
      </Button>
      {uploads.canUpload && running.length > 0 ? <span className="text-caption text-text-secondary tabular-nums">{uploadCopy.tray.folderButtonProgress(count, total)}</span> : null}
    </div>
  );
}
