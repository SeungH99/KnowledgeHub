"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { Icon } from "@/components/ui/icon";
import { cn } from "@/lib/utils";
import { copy } from "./copy";
import { jamoOfKey, toJamo } from "./hangul";
import type { TreeRow } from "./folder-store";
import { Menu, type MenuItem } from "./row-menu";

type FolderRow = Extract<TreeRow, { kind: "folder" }>;

export type FolderTreeProps = {
  /** 트리의 이름(aria-label). */
  label: string;
  rows: TreeRow[];
  /** 현재 폴더. aria-selected는 이 한 행에만 true다(다중 선택 없음). */
  selectedId: string | null;
  expanded: ReadonlySet<string>;
  onToggle: (id: string, open: boolean) => void;
  /** Enter, Space, 클릭: 폴더를 연다(포커스는 트리에 남는다). */
  onSelect: (id: string) => void;
  onRetry: (parentId: string) => void;
  /** F2. canRename이 false인 행에서는 부르지 않는다. */
  onRenameRequest?: (id: string) => void;
  canRename?: (id: string) => boolean;
  /** 이름을 바꾸는 중인 행과 그 자리에 그릴 입력. 그동안 트리 키는 입력 칸이 쓴다. */
  renamingId?: string | null;
  renderRename?: (row: FolderRow) => ReactNode;
  /** 행 메뉴(Shift+F10, 메뉴 키, 오른쪽 클릭). 항목이 없으면 열지 않는다. */
  menuItems?: (id: string) => readonly MenuItem[];
  onMenuSelect?: (id: string, itemId: string) => void;
  /** 고를 수 없는 행의 이유(옮기기 대화상자). 있으면 aria-disabled이고 이유를 보인다. */
  disabledReason?: (id: string) => string | undefined;
  /** 확정 뒤 포커스를 옮길 행. nonce가 바뀔 때마다 한 번 옮긴다. */
  focusRequest?: { id: string; nonce: number } | null;
  className?: string;
};

type Node = { row: TreeRow; children: Node[] };

function nest(rows: readonly TreeRow[]): Node[] {
  const roots: Node[] = [];
  const stack: Node[] = [];
  for (const row of rows) {
    const node: Node = { row, children: [] };
    while (stack.length >= row.level) stack.pop();
    (stack.length ? stack[stack.length - 1].children : roots).push(node);
    stack.push(node);
  }
  return roots;
}

const ROW_BASE = "row relative flex min-w-0 cursor-pointer items-center gap-space-sm rounded-md pr-space-sm text-body text-text hover:bg-surface-muted";
const ROW_HEIGHT = "min-h-tree-row-height-touch xl:my-1 xl:min-h-tree-row-height";

// 트리 값은 DS Sidebar 카드와 DR46·DR48을 따른다. 행 전체가 누름 영역이고 1280px 이상 32px(행 사이 8px), 미만 44px다.
export function FolderTree({
  label,
  rows,
  selectedId,
  expanded,
  onToggle,
  onSelect,
  onRetry,
  onRenameRequest,
  canRename,
  renamingId,
  renderRename,
  menuItems,
  onMenuSelect,
  disabledReason,
  focusRequest,
  className,
}: FolderTreeProps) {
  const idBase = useId();
  const container = useRef<HTMLDivElement>(null);
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [menu, setMenu] = useState<{ id: string; top: number; left: number } | null>(null);
  const typed = useRef<{ text: string; timer: ReturnType<typeof setTimeout> | null }>({ text: "", timer: null });

  const keys = rows.map((row) => (row.kind === "folder" ? row.id : `${row.kind}:${row.parentId}`));
  const folderRows = rows.filter((row): row is FolderRow => row.kind === "folder");
  const navigable = rows.filter((row) => row.kind !== "skeleton");
  const navKey = (row: TreeRow) => (row.kind === "folder" ? row.id : `${row.kind}:${row.parentId}`);

  // 포커스한 행이 접혀서 사라졌으면 현재 폴더(없으면 첫 행)가 Tab 정차 지점이다.
  const stopKey = focusedId && keys.includes(focusedId) ? focusedId : selectedId && keys.includes(selectedId) ? selectedId : (keys[0] ?? null);

  const rowElement = (key: string) => container.current?.querySelector<HTMLElement>(`[data-row-key="${CSS.escape(key)}"]`) ?? null;
  const focusKey = (key: string | undefined) => {
    if (!key) return;
    setFocusedId(key);
    rowElement(key)?.focus();
  };

  // 확정 뒤 포커스: 요청한 행이 아직 그려지지 않았으면(읽는 중) 그려지는 순간 한 번만 옮긴다.
  const appliedNonce = useRef(0);
  const rowKeys = keys.join("|");
  useEffect(() => {
    if (!focusRequest || appliedNonce.current === focusRequest.nonce) return;
    const element = rowElement(focusRequest.id);
    if (!element) return;
    appliedNonce.current = focusRequest.nonce;
    setFocusedId(focusRequest.id);
    element.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusRequest?.nonce, rowKeys]);

  function openMenu(id: string, anchor: HTMLElement) {
    if (!menuItems || menuItems(id).length === 0) return;
    const box = container.current?.getBoundingClientRect();
    const rect = anchor.getBoundingClientRect();
    setMenu({ id, top: rect.bottom - (box?.top ?? 0) + (container.current?.scrollTop ?? 0), left: 8 });
  }

  function closeMenu(reason: "select" | "escape" | "tab" | "outside", id: string) {
    setMenu(null);
    if (reason !== "outside") rowElement(id)?.focus();
  }

  function activate(row: TreeRow) {
    if (row.kind === "retry") return onRetry(row.parentId);
    if (row.kind !== "folder" || disabledReason?.(row.id)) return;
    onSelect(row.id);
  }

  // 이름 찾기는 자모 열로 비교한다(hangul.ts). 한글 IME가 켜져 있으면 key가 "Process"라 물리 키로 자모를 알아낸다.
  function typeAhead(jamo: string, from: number) {
    const state = typed.current;
    if (state.timer) clearTimeout(state.timer);
    state.text += jamo;
    state.timer = setTimeout(() => (state.text = ""), 700);
    const letters = [...state.text];
    const repeated = letters.every((letter) => letter === letters[0]);
    const needle = repeated ? letters[0] : state.text;
    const start = repeated ? from + 1 : from;
    const ordered = [...folderRows.slice(start), ...folderRows.slice(0, start)];
    focusKey(ordered.find((row) => toJamo(row.name).startsWith(needle))?.id);
  }

  function onKeyDown(event: KeyboardEvent<HTMLElement>) {
    const target = event.target as HTMLElement;
    if (target.closest("input, textarea, [role=menu]")) return;
    const current = navigable.find((row) => navKey(row) === stopKey);
    if (!current) return;
    const at = navigable.indexOf(current);
    const step = (to: number) => {
      event.preventDefault();
      const next = navigable[Math.min(Math.max(to, 0), navigable.length - 1)];
      focusKey(next && navKey(next));
    };
    if (event.shiftKey && event.key === "F10") {
      event.preventDefault();
      if (current.kind === "folder") openMenu(current.id, rowElement(current.id) as HTMLElement);
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    switch (event.key) {
      case "ContextMenu":
        event.preventDefault();
        if (current.kind === "folder") openMenu(current.id, rowElement(current.id) as HTMLElement);
        return;
      case "ArrowDown":
        return step(at + 1);
      case "ArrowUp":
        return step(at - 1);
      case "Home":
        return step(0);
      case "End":
        return step(navigable.length - 1);
      case "ArrowRight":
        event.preventDefault();
        if (current.kind !== "folder" || !current.hasChildren) return;
        if (!current.expanded) onToggle(current.id, true);
        else if (navigable[at + 1] && navigable[at + 1].level > current.level) focusKey(navKey(navigable[at + 1]));
        return;
      case "ArrowLeft": {
        event.preventDefault();
        if (current.kind === "folder" && current.expanded) return onToggle(current.id, false);
        const parentKey = current.kind === "folder" ? current.parentId : current.parentId;
        if (parentKey && keys.includes(parentKey)) focusKey(parentKey);
        return;
      }
      case "Enter":
      case " ":
        event.preventDefault();
        return activate(current);
      case "F2":
        event.preventDefault();
        if (current.kind === "folder" && onRenameRequest && (canRename?.(current.id) ?? true)) onRenameRequest(current.id);
        return;
      default:
        {
          const jamo = event.key.length === 1 && !event.nativeEvent.isComposing ? toJamo(event.key) : jamoOfKey(event.code, event.shiftKey);
          if (jamo) {
            event.preventDefault();
            typeAhead(jamo, Math.max(folderRows.findIndex((row) => row.id === stopKey), 0));
          }
        }
    }
  }

  function onRowClick(event: MouseEvent, row: TreeRow) {
    if ((event.target as HTMLElement).closest("input, textarea")) return;
    const li = (event.currentTarget as HTMLElement).closest<HTMLElement>("[data-row-key]");
    if (row.kind === "folder" && (event.target as HTMLElement).closest("[data-testid=tree-chevron]")) {
      onToggle(row.id, !row.expanded);
      li?.focus();
      setFocusedId(row.id);
      return;
    }
    li?.focus();
    setFocusedId(navKey(row));
    activate(row);
  }

  function renderNode(node: Node): ReactNode {
    const { row } = node;
    if (row.kind === "skeleton") {
      return (
        <li key={`skeleton:${row.parentId}`} role="none" data-testid="tree-skeleton" aria-hidden="true" className="flex min-h-tree-row-height-touch items-center xl:min-h-tree-row-height" >
          <div className="h-3.5 w-32 rounded-sm bg-surface-muted motion-safe:animate-skeleton" style={{ marginLeft: 16 * row.level + 8 }} />
        </li>
      );
    }
    const key = navKey(row);
    const common = {
      "data-row-key": key,
      "aria-level": row.level,
      tabIndex: key === stopKey ? 0 : -1,
      className: cn(
        "list-none outline-none",
        "[&:focus-visible>.row]:outline-2 [&:focus-visible>.row]:-outline-offset-2 [&:focus-visible>.row]:outline-focus",
      ),
    };
    const indent = { paddingLeft: 8 + 16 * (row.level - 1) };

    if (row.kind === "retry") {
      return (
        <li key={key} role="treeitem" aria-selected="false" aria-setsize={1} aria-posinset={1} {...common}>
          <div className={cn(ROW_BASE, ROW_HEIGHT, "text-danger-text")} style={indent} onClick={(event) => onRowClick(event, row)}>
            <span className="size-4 shrink-0" aria-hidden="true" />
            <span>{copy.treeFailed}</span>
            <span className="ml-auto shrink-0 rounded-md border border-border-control bg-surface px-space-sm text-label whitespace-nowrap text-text" aria-hidden="true">
              {copy.retry}
            </span>
          </div>
        </li>
      );
    }

    const reason = disabledReason?.(row.id);
    const selected = row.id === selectedId;
    const labelId = `${idBase}-${row.id}-label`;
    const reasonId = `${idBase}-${row.id}-reason`;
    return (
      <li
        key={key}
        role="treeitem"
        aria-selected={selected}
        aria-expanded={row.hasChildren ? row.expanded : undefined}
        aria-setsize={row.setSize}
        aria-posinset={row.posInSet}
        aria-labelledby={labelId}
        aria-describedby={reason ? reasonId : undefined}
        aria-disabled={reason ? true : undefined}
        {...common}
      >
        <div
          className={cn(ROW_BASE, ROW_HEIGHT, selected && "bg-surface-muted font-medium shadow-[inset_0_0_0_1px_var(--color-border-control)]", reason && "cursor-not-allowed text-text-muted hover:bg-transparent")}
          style={indent}
          onClick={(event) => onRowClick(event, row)}
          onContextMenu={(event) => {
            if (!menuItems || menuItems(row.id).length === 0) return;
            event.preventDefault();
            openMenu(row.id, event.currentTarget);
          }}
        >
          <span data-testid="tree-chevron" aria-hidden="true" className="flex size-6 shrink-0 items-center justify-center">
            {row.hasChildren ? (
              <Icon name="chevron-right" className={cn("motion-safe:transition-transform motion-safe:duration-150 motion-safe:ease-ui-out", row.expanded && "rotate-90")} />
            ) : null}
          </span>
          <Icon name={row.expanded ? "folder-open" : "folder"} />
          {renamingId === row.id && renderRename ? (
            renderRename(row)
          ) : (
            <span id={labelId} className="min-w-0 flex-1 truncate">
              {row.name}
            </span>
          )}
          {reason ? (
            <span id={reasonId} className="shrink-0 text-caption text-text-muted">
              {reason}
            </span>
          ) : null}
        </div>
        {renamingId === row.id ? <span id={labelId} hidden>{row.name}</span> : null}
        {node.children.length > 0 ? (
          <ul role="group" className="m-0 list-none p-0">
            {node.children.map(renderNode)}
          </ul>
        ) : null}
      </li>
    );
  }

  const menuRow = menu ? folderRows.find((row) => row.id === menu.id) : null;
  return (
    <div ref={container} className={cn("relative", className)}>
      <ul
        role="tree"
        aria-label={label}
        onKeyDown={onKeyDown}
        onFocus={(event) => {
          // 포커스가 어떤 경로로 오든(탭, 클릭, 프로그램) 그 행이 Tab 정차 지점(roving tabindex)이 된다.
          const key = (event.target as HTMLElement).closest<HTMLElement>("[data-row-key]")?.dataset.rowKey;
          if (key && event.target === event.currentTarget.querySelector(`[data-row-key="${CSS.escape(key)}"]`)) setFocusedId(key);
        }}
        className="m-0 list-none p-0"
      >
        {nest(rows).map(renderNode)}
      </ul>
      {menu && menuRow && menuItems ? (
        <Menu
          label={copy.rowActions(menuRow.name)}
          items={menuItems(menu.id)}
          onSelect={(itemId) => onMenuSelect?.(menu.id, itemId)}
          onClose={(reason) => closeMenu(reason, menu.id)}
          className="absolute"
          style={{ top: menu.top, left: menu.left }}
        />
      ) : null}
    </div>
  );
}
