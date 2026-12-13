"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { useMediaQuery } from "@/hooks/use-media-query";
import { DocStatus } from "@/components/ui/doc-status";
import { FORMAT_ICON_NAMES, FormatIcon, Icon, type FormatIconKey } from "@/components/ui/icon";
import { Skeleton } from "@/components/ui/skeleton";
import type { DocumentItem, FolderItem } from "@/lib/api/library";
import { FillButton } from "@/components/upload/fill-button";
import { documentPath, editPath, viewPath } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { CREATABLE_GRADES, copy } from "./copy";
import { useFolderMenu } from "./folder-menu";
import { InlineName } from "./inline-name";
import { Menu } from "./row-menu";
import { formatOfName, sortRows, type ListRow, type SortState } from "./tree-model";
import { useExplorer } from "./use-explorer";

const CELL = "px-space-md py-space-sm align-middle";
const date = new Intl.DateTimeFormat("ko-KR", { month: "long", day: "numeric" });
const dateWithYear = new Intl.DateTimeFormat("ko-KR", { year: "numeric", month: "long", day: "numeric" });

function modified(iso: string): ReactNode {
  const value = new Date(iso);
  const sameYear = value.getFullYear() === new Date().getFullYear();
  return <time dateTime={iso}>{(sameYear ? date : dateWithYear).format(value)}</time>;
}

const iconKey = (format: string): FormatIconKey => ((FORMAT_ICON_NAMES as string[]).includes(format) ? (format as FormatIconKey) : "txt");

function SortHeader({ label, sortKey, sort, onSort, className }: { label: string; sortKey: SortState["key"]; sort: SortState; onSort: (key: SortState["key"]) => void; className?: string }) {
  const active = sort.key === sortKey;
  return (
    <th scope="col" aria-sort={active ? (sort.direction === "asc" ? "ascending" : "descending") : "none"} className={cn(CELL, "text-left", className)}>
      <button type="button" onClick={() => onSort(sortKey)} className="inline-flex min-h-touch-target cursor-pointer items-center gap-space-xs border-0 bg-transparent p-0 text-label text-text">
        {label}
        <Icon name="chevron-down" className={cn("motion-safe:transition-transform motion-safe:duration-150 motion-safe:ease-ui-out", active ? (sort.direction === "asc" ? "rotate-180" : "") : "opacity-40")} />
      </button>
    </th>
  );
}

/** 행 끝 [⋯]와 그 메뉴(폴더 행). 단추가 메뉴를 열고 닫는다. 메뉴 항목이 없으면 그리지 않는다. */
function RowActions({ folder, body }: { folder: FolderItem; body: React.RefObject<HTMLElement | null> }) {
  const menu = useFolderMenu();
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const items = menu.items(folder);
  if (items.length === 0) return null;
  return (
    <div className="relative shrink-0">
      <Button ref={trigger} variant="ghost" size="icon" aria-label={copy.rowActions(folder.name)} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <Icon name="ellipsis" />
      </Button>
      {open ? (
        <Menu
          label={copy.rowActions(folder.name)}
          items={items}
          onSelect={(itemId) => menu.run(folder.id, itemId, "list")}
          onClose={(reason) => {
            setOpen(false);
            if (reason === "escape" || reason === "tab") trigger.current?.focus();
          }}
          className="absolute top-full right-0"
          trigger={trigger.current}
        />
      ) : null}
    </div>
  );
}

/** 행 끝 [⋯]와 그 메뉴(문서 행, 관리 범위 안 문서만). 원문 편집기가 있는 형식은 "편집"이 먼저다(KH-S09). */
function DocumentActions({ document }: { document: DocumentItem }) {
  const router = useRouter();
  const { orgId, formats } = useExplorer();
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  // 편집은 원문 편집기가 있는 형식(형식 표의 편집 등급)이고 내용이 있거나 저장 전인 문서만이다. 파일 대기 문서는 편집할 내용이 없다.
  const editable = document.lifecycle !== "UPLOAD_PENDING" && CREATABLE_GRADES.includes(formats.find((item) => item.format === document.format)?.edit_grade ?? "UPLOAD_ONLY");
  const items = [...(editable ? [{ id: "edit", label: copy.menu.edit }] : []), { id: "detail", label: copy.menu.detail }];
  return (
    <div className="relative shrink-0">
      <Button ref={trigger} variant="ghost" size="icon" aria-label={copy.rowActions(document.title)} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <Icon name="ellipsis" />
      </Button>
      {open ? (
        <Menu
          label={copy.rowActions(document.title)}
          items={items}
          onSelect={(itemId) => router.push(itemId === "edit" ? editPath(orgId, document.id) : documentPath(orgId, document.id))}
          onClose={(reason) => {
            setOpen(false);
            if (reason === "escape" || reason === "tab") trigger.current?.focus();
          }}
          className="absolute top-full right-0"
          trigger={trigger.current}
        />
      ) : null}
    </div>
  );
}

const isLive = (document: DocumentItem) => document.target_job?.status === "QUEUED" || document.target_job?.status === "RUNNING";
const pendingExpired = (document: DocumentItem) => Boolean(document.pending_expires_at) && Date.parse(document.pending_expires_at as string) < Date.now();

/** 새 버전 칸(문서 한 건): 파일 대기면 [파일 채우기], 상태를 못 읽었으면 문구와 [다시 조회], 아니면 작업 상태. */
function JobCell({ document, none }: { document: DocumentItem; none?: ReactNode }) {
  const explorer = useExplorer();
  if (document.lifecycle === "UPLOAD_PENDING") {
    return <FillButton document={{ id: document.id, title: document.title, format: document.format, folderId: explorer.currentId ?? "" }} name={document.title} />;
  }
  if (explorer.list.status === "ready" && explorer.list.stale && isLive(document)) {
    return (
      <span className="inline-flex flex-col items-start gap-space-xs">
        <span className="text-caption text-text-secondary">{copy.statusFailed}</span>
        <Button variant="secondary" aria-label={copy.recheckLabel(document.title)} onClick={() => void explorer.refreshList()}>
          {copy.recheck}
        </Button>
      </span>
    );
  }
  return document.target_job ? <DocStatus kind="job" version={document.target_job.version_no} state={document.target_job.status} /> : (none ?? null);
}

/** 문서 상태 한 줄씩(좁은 폭의 이름 아래 보조 줄). 상태 필드가 없는 문서(관리 범위 밖)와 폴더는 그리지 않는다. */
function StatusLines({ document }: { document: DocumentItem }) {
  if (document.lifecycle === undefined) return null;
  if (document.lifecycle === "DRAFT") return <span className="text-caption text-text-secondary">{copy.draftState}</span>;
  if (document.lifecycle === "UPLOAD_PENDING") {
    return (
      <>
        <span className="text-caption text-text-secondary">{pendingExpired(document) ? copy.expiredState : copy.pendingState}</span>
        <JobCell document={document} />
      </>
    );
  }
  return (
    <>
      <DocStatus kind="active" version={document.active_version?.version_no ?? null} />
      <JobCell document={document} />
    </>
  );
}

/** 폴더와 문서의 5열 목록(DR32). 폴더가 위, 안은 가나다순(DR54). 열 머리로 이름·수정 정렬(세부 확정 10). 768 미만은 한 줄 행(DR47). */
export function ExplorerList({ folders, documents }: { folders: FolderItem[]; documents: DocumentItem[] }) {
  const explorer = useExplorer();
  const wide = useMediaQuery("(min-width: 768px)");
  const [sort, setSort] = useState<SortState>({ key: "name", direction: "asc" });
  const body = useRef<HTMLTableSectionElement & HTMLUListElement>(null);
  const admin = explorer.isAdmin;
  const columns = admin ? 6 : 3;

  const rows: ListRow[] = [
    ...folders.map((folder): ListRow => ({ kind: "folder", id: folder.id, name: folder.name, updatedAt: null })),
    ...documents.map((document): ListRow => ({ kind: "document", id: document.id, name: document.title, updatedAt: document.updated_at })),
  ];
  const sorted = sortRows(rows, sort);
  const folderById = new Map(folders.map((folder) => [folder.id, folder]));
  const documentById = new Map(documents.map((document) => [document.id, document]));

  function onSort(key: SortState["key"]) {
    setSort((previous) => (previous.key === key ? { key, direction: previous.direction === "asc" ? "desc" : "asc" } : { key, direction: key === "name" ? "asc" : "desc" }));
  }

  // 확정 뒤 포커스: 요청한 행이 그려지면 한 번만 옮긴다.
  const applied = useRef(0);
  const target = explorer.focusTarget;
  useEffect(() => {
    if (!target || target.area !== "list" || applied.current === target.nonce) return;
    const row = body.current?.querySelector<HTMLElement>(`[data-row-id="${CSS.escape(target.id)}"]`);
    if (!row) return;
    applied.current = target.nonce;
    row.focus();
  });

  const draft = explorer.draft;
  // 새로 만들기 항목을 바꾸면 이름 칸을 새로 그려 새 기본 이름과 선택 범위를 쓴다.
  const draftKey = draft ? (draft.kind === "document" ? `document:${draft.format.format}` : "folder") : null;
  const open = (folder: FolderItem) => {
    explorer.openFolder(folder.id);
    explorer.focusRow("heading", "title");
  };

  const nameBlock = (row: ListRow, folder: FolderItem | undefined, document: DocumentItem | undefined, openClass: string) => {
    if (explorer.renaming?.area === "list" && explorer.renaming.id === row.id && folder) {
      return <InlineName label={copy.renameFieldLabel(folder.name)} initial={folder.name} onSubmit={(value) => explorer.submitRename(folder.id, value)} onCancel={explorer.cancelRename} />;
    }
    if (folder) {
      return (
        <button type="button" onClick={() => open(folder)} className={cn("cursor-pointer border-0 bg-transparent p-0 text-left text-body text-primary underline underline-offset-2", openClass)}>
          <span data-name>{row.name}</span>
        </button>
      );
    }
    if (document?.can_manage === true) {
      return (
        <Link href={documentPath(explorer.orgId, document.id)} className={cn("break-words text-left text-body text-primary underline underline-offset-2", openClass)}>
          <span data-name>{row.name}</span>
        </Link>
      );
    }
    // 관리할 수 없는 문서(MEMBER·DEMO, 관리 범위 밖 문서)는 열람 전용 문서 화면(KH-S10)으로 연다. 판정은 서버가 요청마다 한다.
    if (document) {
      return (
        <Link href={viewPath(explorer.orgId, document.id)} className={cn("break-words text-left text-body text-primary underline underline-offset-2", openClass)}>
          <span data-name>{row.name}</span>
        </Link>
      );
    }
    return <span data-name className="break-words">{row.name}</span>;
  };

  if (!wide) {
    // 768 미만: 열 머리 없는 한 줄 행. 이름(아이콘, 링크)과 그 아래 검색 중·새 버전 두 줄, 끝에 [⋯]. 행 전체가 44px 이상의 누름 영역이다.
    return (
      <ul ref={body} aria-label={copy.listCaption(explorer.current?.name ?? "")} className="m-0 list-none p-0">
        {draftKey ? (
          <li className="border-b border-border bg-surface-muted p-space-sm">
            <DraftRow key={draftKey} columns={1} bare />
          </li>
        ) : null}
        {sorted.map((row) => {
          const folder = row.kind === "folder" ? folderById.get(row.id) : undefined;
          const document = row.kind === "document" ? documentById.get(row.id) : undefined;
          return (
            <li key={`${row.kind}:${row.id}`} data-row-id={row.id} tabIndex={-1} className="flex min-h-touch-target items-start gap-space-sm border-b border-border py-space-xs outline-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus">
              <div className="flex min-w-0 flex-1 items-start gap-space-sm">
                <span className="flex min-h-touch-target items-center">{folder ? <Icon name="folder" /> : <FormatIcon format={iconKey(document?.format ?? "txt")} />}</span>
                <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5">
                  {nameBlock(row, folder, document, "flex min-h-touch-target flex-1 items-center py-0")}
                  {document?.editing_by ? <span className="text-caption text-text-muted">{`${document.editing_by.display_name} 편집 중`}</span> : null}
                  {document && admin ? <StatusLines document={document} /> : null}
                  {document && !admin && row.updatedAt ? <span className="text-caption text-text-muted">{modified(row.updatedAt)}</span> : null}
                </div>
              </div>
              {folder ? <RowActions folder={folder} body={body} /> : null}
              {document?.can_manage === true ? <DocumentActions document={document} /> : null}
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table aria-label={copy.listCaption(explorer.current?.name ?? "")} className="w-full border-collapse text-body">
        <thead>
          <tr className="border-b border-border">
            <SortHeader label={copy.columns.name} sortKey="name" sort={sort} onSort={onSort} />
            {admin ? (
              <>
                <th scope="col" className={cn(CELL, "text-left text-label")}>{copy.columns.active}</th>
                <th scope="col" className={cn(CELL, "text-left text-label")}>{copy.columns.job}</th>
                <th scope="col" className={cn(CELL, "text-left text-label max-lg:hidden")}>{copy.columns.scope}</th>
              </>
            ) : null}
            <SortHeader label={copy.columns.updated} sortKey="updated" sort={sort} onSort={onSort} className="max-xl:hidden" />
            <th scope="col" className={cn(CELL, "text-left text-label")}>
              <span className="sr-only">{copy.columns.actions}</span>
            </th>
          </tr>
        </thead>
        <tbody ref={body}>
          {draftKey ? <DraftRow key={draftKey} columns={columns} /> : null}
          {sorted.map((row) => {
            const folder = row.kind === "folder" ? folderById.get(row.id) : undefined;
            const document = row.kind === "document" ? documentById.get(row.id) : undefined;
            return (
              <tr key={`${row.kind}:${row.id}`} data-row-id={row.id} tabIndex={-1} className="border-b border-border outline-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus">
                <td className={cn(CELL, "min-w-0")}>
                  <div className="flex min-h-touch-target items-center gap-space-sm">
                    {folder ? <Icon name="folder" /> : <FormatIcon format={iconKey(document?.format ?? "txt")} />}
                    <div className="flex min-w-0 flex-col">
                      {nameBlock(row, folder, document, "")}
                      {document?.editing_by ? <span className="text-caption text-text-muted">{`${document.editing_by.display_name} 편집 중`}</span> : null}
                    </div>
                  </div>
                </td>
                {admin ? <StatusCells document={document} folder={folder} /> : null}
                <td className={cn(CELL, "whitespace-nowrap text-text-muted max-xl:hidden")}>{row.updatedAt ? modified(row.updatedAt) : copy.noValue}</td>
                <td className={cn(CELL, "w-14")}>
                  {folder ? <RowActions folder={folder} body={body} /> : null}
                  {document?.can_manage === true ? <DocumentActions document={document} /> : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function DraftRow({ columns, bare = false }: { columns: number; bare?: boolean }) {
  const explorer = useExplorer();
  const draft = explorer.draft;
  const [name, setName] = useState(draft?.kind === "document" ? `${copy.defaultDocumentBase}${draft.format.extensions[0]}` : copy.defaultFolderName);
  if (!draft) return null;
  const isDocument = draft.kind === "document";
  const format = isDocument ? (formatOfName(name, explorer.formats)?.format ?? draft.format.format) : "";
  const field = (
        <InlineName
          label={isDocument ? copy.newDocumentName : copy.newFolderName}
          initial={name}
          selectLength={isDocument ? copy.defaultDocumentBase.length : undefined}
          onChange={setName}
          onSubmit={explorer.submitDraft}
          onCancel={explorer.cancelDraft}
          leading={isDocument ? <FormatIcon format={iconKey(format)} /> : <Icon name="folder" />}
        />
  );
  if (bare) return field;
  return (
    <tr className="border-b border-border bg-surface-muted">
      <td colSpan={columns} className={CELL}>
        {field}
      </td>
    </tr>
  );
}

function StatusCells({ document, folder }: { document: DocumentItem | undefined; folder: FolderItem | undefined }) {
  const none = <span className="text-text-muted">{copy.noValue}</span>;
  // 관리 범위 밖 문서(can_manage false)와 폴더는 상태 필드가 없다. 짐작해 채우지 않는다.
  if (!document || document.lifecycle === undefined) {
    // 폴더는 서버가 준 기본 열람 범위만 보인다(부서 이름은 폴더 응답에 없다).
    const folderScope = folder?.default_scope ? (folder.default_scope.visibility === "ORG" ? copy.scopeOrg : copy.scopeDepartments) : copy.noValue;
    return (
      <>
        <td className={CELL}>{none}</td>
        <td className={CELL}>{none}</td>
        <td className={cn(CELL, "max-lg:hidden", !folder && "text-text-muted")}>{folder ? folderScope : none}</td>
      </>
    );
  }
  const active =
    document.lifecycle === "DRAFT" ? <span className="text-text-secondary">{copy.draftState}</span>
    : document.lifecycle === "UPLOAD_PENDING" ? <span className="text-text-secondary">{pendingExpired(document) ? copy.expiredState : copy.pendingState}</span>
    : <DocStatus kind="active" version={document.active_version?.version_no ?? null} />;
  const job = <JobCell document={document} none={none} />;
  const scope = document.visibility ? (document.visibility.type === "ORG" ? copy.scopeOrg : document.visibility.departments.map((department) => department.name).join(", ") || copy.scopeDepartments) : copy.noValue;
  return (
    <>
      <td className={CELL}>{active}</td>
      <td className={CELL}>{job}</td>
      <td className={cn(CELL, "max-lg:hidden")}>{scope}</td>
    </>
  );
}

/** 목록 골격 6행(DR40). 읽을 내용이 없어 스크린리더는 건너뛴다. */
export function ListSkeleton() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-space-md p-space-md">
      {Array.from({ length: 6 }, (_, index) => (
        <Skeleton key={index} className="h-4 w-full" />
      ))}
    </div>
  );
}
