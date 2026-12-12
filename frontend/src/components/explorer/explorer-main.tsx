"use client";

import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { cn } from "@/lib/utils";
import { copy } from "./copy";
import { ExplorerList, ListSkeleton } from "./explorer-list";
import { sortFolders } from "./tree-model";
import { DropZone } from "@/components/upload/drop-zone";
import { UploadMenu } from "@/components/upload/upload-menu";
import { useListRefresh } from "./use-list-refresh";
import { useExplorer } from "./use-explorer";

/** 현재 위치(breadcrumb), 폴더 이름 h1, [이 폴더에 질문], 목록과 그 상태(DR40, DR35). */
export function ExplorerMain() {
  const explorer = useExplorer();
  const { current, store, list } = explorer;
  const heading = useRef<HTMLHeadingElement>(null);
  const applied = useRef(0);
  const target = explorer.focusTarget;
  useEffect(() => {
    if (!target || target.area !== "heading" || target.id !== "title" || applied.current === target.nonce) return;
    applied.current = target.nonce;
    heading.current?.focus();
  });

  const trail: { id: string; name: string }[] = [];
  for (let at = current; at; at = at.parent_id ? (store.nodes[at.parent_id]?.folder ?? null) : null) trail.unshift({ id: at.id, name: at.name });

  const children = current ? (store.nodes[current.id]?.children ?? null) : null;
  const childStatus = current ? store.nodes[current.id]?.status : undefined;
  const folders = sortFolders((children ?? []).map((id) => store.nodes[id].folder));
  const documents = list.status === "ready" ? list.documents : [];
  useListRefresh(documents, list.status === "ready");
  // 서버가 루트 폴더를 하나도 주지 않으면(MEMBER·DEMO에게 볼 수 있는 문서가 없는 조직) 읽을 것이 없다. 골격이 아니라 빈 상태다.
  const noRoot = store.rootStatus === "ready" && store.rootId === null;
  const rootFailed = store.rootStatus === "error"; // 트리 제자리에서 알린다(DR40). 본문은 비워 둔다.
  const failed = !rootFailed && (list.status === "error" || childStatus === "error");
  const loading = !noRoot && !failed && !rootFailed && (!current || list.status === "loading" || children === null);
  const empty = !rootFailed && noRoot || (!loading && !failed && folders.length === 0 && documents.length === 0 && !explorer.draft);

  return (
    <div className="flex flex-col gap-space-base p-space-base md:p-space-lg">
      <p role="status" className="sr-only">
        {explorer.announcement || (loading ? copy.loadingList : "")}
      </p>
      {current ? (
        <nav aria-label={copy.breadcrumbLabel} className="max-md:hidden">
          <ol className="m-0 flex list-none flex-wrap items-center gap-space-xs p-0 text-caption text-text-secondary">
            {trail.map((item, index) => (
              <li key={item.id} className="flex items-center gap-space-xs">
                {index > 0 ? <Icon name="chevron-right" /> : null}
                {index === trail.length - 1 ? (
                  <span aria-current="page">{item.name}</span>
                ) : (
                  <button type="button" onClick={() => explorer.openFolder(item.id)} className="cursor-pointer border-0 bg-transparent p-0 text-caption text-text-secondary underline-offset-2 hover:underline">
                    {item.name}
                  </button>
                )}
              </li>
            ))}
          </ol>
        </nav>
      ) : null}
      <div className="flex flex-col gap-space-md md:flex-row md:flex-wrap md:items-center md:justify-between">
        <h1 ref={heading} tabIndex={-1} className="m-0 min-w-0 font-head text-heading text-text outline-none max-md:sr-only">
          {current?.name ?? (explorer.isAdmin ? copy.title.admin : copy.title.reader)}
        </h1>
        {current ? (
          <Button variant="secondary" className="w-full md:w-auto" onClick={() => explorer.askIn(current.id)}>
            <Icon name="message-square" />
            {copy.askInFolder}
          </Button>
        ) : null}
      </div>
      {explorer.failure ? (
        <InlineAlert variant="danger" title={explorer.failure.split("\n")[0]}>
          {explorer.failure.split("\n")[1]}
        </InlineAlert>
      ) : null}
      <DropZone>
      {failed ? (
        <div className="flex flex-col items-start gap-space-md">
          <InlineAlert variant="danger" title={copy.listFailed.title}>
            {copy.listFailed.body}
          </InlineAlert>
          <Button variant="secondary" onClick={explorer.retryList}>
            <Icon name="rotate-cw" />
            {copy.retry}
          </Button>
        </div>
      ) : rootFailed ? null : loading ? (
        <ListSkeleton />
      ) : empty ? (
        explorer.canCreate ? (
          <div className={cn("flex flex-col items-start gap-space-md rounded-md border border-border bg-surface p-space-lg")}>
            <strong className="font-medium text-text">{copy.emptyAdmin.title}</strong>
            <p className="m-0 text-text-secondary">{copy.emptyAdmin.body}</p>
            <UploadMenu variant="text" />
          </div>
        ) : (
          <p className="m-0 text-text-secondary">{copy.emptyReader}</p>
        )
      ) : (
        <ExplorerList folders={folders} documents={documents} />
      )}
      </DropZone>
    </div>
  );
}
