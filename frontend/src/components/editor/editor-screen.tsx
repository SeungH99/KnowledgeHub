"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { RestrictedScreen } from "@/components/admin/restricted-screen";
import { useOrg } from "@/components/app-shell/org-shell";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { DocStatus } from "@/components/ui/doc-status";
import { FORMAT_ICON_NAMES, FormatIcon, Icon, type FormatIconKey } from "@/components/ui/icon";
import { InlineAlert, StatePanel } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import { useMediaQuery } from "@/hooks/use-media-query";
import { findFolderChain } from "@/lib/api/folder-path";
import { documentPath, documentsPath, viewPath } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { CodeEditor } from "./code-editor";
import { ConflictDialog } from "./conflict-dialog";
import { editorCopy } from "./copy";
import { PreviewFrame } from "./preview-frame";
import { PreviousPanelView } from "./previous-panel";
import { ScopeDialog } from "./scope-dialog";
import { StatusLine } from "./status-line";
import { useEditorSession } from "./use-editor-session";

// KH-S09 문서 편집기(원문 평문: 마크다운·텍스트). ADMIN 전용이고 권한은 서버가 요청마다 판정한다(관리 범위 AND 열람 범위). 이 화면은 역할로 막고
// 서버가 거절하면 "열 수 없는 문서" 중립 안내를 보인다. 상태와 동작은 use-editor-session, 여기는 배치만이다(1280 이상 나란히, 768~1279 탭, 768 미만 읽기 전용).

const iconKey = (format: string): FormatIconKey => ((FORMAT_ICON_NAMES as string[]).includes(format) ? (format as FormatIconKey) : "txt");

export function EditorScreen({ documentId }: { documentId: string }) {
  const { org } = useOrg();
  if (org.role !== "ADMIN") return <RestrictedScreen role={org.role === "DEMO" ? "DEMO" : "MEMBER"} orgId={org.id} />;
  return <AdminEditor documentId={documentId} />;
}

function Crumbs({ orgId, folderId, title }: { orgId: string; folderId: string | undefined; title: string }) {
  const [names, setNames] = useState<string[]>([]);
  useEffect(() => {
    if (!folderId) return;
    const controller = new AbortController();
    findFolderChain(orgId, folderId, controller.signal).then(
      (found) => !controller.signal.aborted && setNames(found ? found.chain.map((folder) => folder.name) : []),
      () => undefined,
    );
    return () => controller.abort();
  }, [orgId, folderId]);
  return (
    <nav aria-label={editorCopy.crumbLabel} className="flex min-w-0 flex-wrap items-center gap-space-xs text-caption text-text-muted">
      {names.map((name, index) => (
        <span key={`${index}:${name}`} className="inline-flex items-center gap-space-xs">
          {name}
          <Icon name="chevron-right" />
        </span>
      ))}
      <span aria-current="page" className="text-text-secondary">
        {title}
      </span>
    </nav>
  );
}

function AdminEditor({ documentId }: { documentId: string }) {
  const { org, session } = useOrg();
  const desktop = useMediaQuery("(min-width: 768px)");
  const wide = useMediaQuery("(min-width: 1280px)");
  const model = useEditorSession({ orgId: org.id, documentId, userName: session.user.display_name, adminScope: org.admin_scope ?? null, desktop });
  const [tab, setTab] = useState<"source" | "preview">("source");
  const saveButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const tabsId = useId();
  const { detail, open } = model;

  // 사본 패널을 닫으면 저장 단추로 돌아간다.
  useEffect(() => {
    if (model.focusSave > 0) saveButton.current?.focus();
  }, [model.focusSave]);

  if (open.kind === "unavailable") {
    return (
      <div className="p-space-base md:p-space-lg">
        <StatePanel
          title={editorCopy.openFailed.unavailable.title}
          action={
            <Link href={documentsPath(org.id)} className="inline-flex min-h-touch-target items-center text-primary underline underline-offset-2">
              {editorCopy.back}
            </Link>
          }
        >
          {editorCopy.openFailed.unavailable.body}
        </StatePanel>
      </div>
    );
  }
  if (!detail || open.kind === "loading") {
    return (
      <div role="status" aria-label={editorCopy.loading} className="flex flex-col gap-space-md p-space-base md:p-space-lg">
        <Skeleton className="h-6 w-1/3" />
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  const back = (
    <Link href={model.listPath(false)} className="inline-flex min-h-touch-target w-fit items-center gap-space-xs text-caption text-primary underline underline-offset-2">
      <span aria-hidden="true">←</span>
      {editorCopy.back}
    </Link>
  );
  const title = (
    <h1 ref={heading} tabIndex={-1} className="m-0 flex min-w-0 items-center gap-space-sm font-head text-heading text-text outline-none">
      <FormatIcon format={iconKey(detail.format)} />
      <span className="min-w-0 break-words">{detail.title}</span>
    </h1>
  );

  if (open.kind === "failed" || open.kind === "unsupported" || open.kind === "narrow") {
    const lines = open.kind === "failed" ? open.lines : open.kind === "unsupported" ? [...editorCopy.openFailed.unsupported] : [editorCopy.narrow];
    return (
      <div className="flex max-w-answer-max flex-col items-start gap-space-md p-space-base md:p-space-lg">
        {back}
        {title}
        <InlineAlert variant={open.kind === "narrow" ? "info" : "danger"} title={lines[0]}>
          {lines[1]}
        </InlineAlert>
        {open.kind === "failed" && open.retryable ? (
          <Button variant="secondary" onClick={() => void model.retryOpen()}>
            <Icon name="rotate-cw" />
            {editorCopy.openFailed.retry}
          </Button>
        ) : null}
        {open.kind === "narrow" && detail.lifecycle === "READY" ? (
          <Link href={viewPath(org.id, detail.id)} className="inline-flex min-h-touch-target items-center text-primary underline underline-offset-2">
            {editorCopy.narrowView}
          </Link>
        ) : null}
        {open.kind === "unsupported" ? (
          <Link href={documentPath(org.id, detail.id)} className="inline-flex min-h-touch-target items-center text-primary underline underline-offset-2">
            {detail.title}
          </Link>
        ) : null}
      </div>
    );
  }

  const editing = model.mode === "editing";
  const readOnly = !editing || model.saving;
  const lockBand = model.mode === "locked" || (model.mode === "lost" && model.otherHolds);
  const showNotice = model.notice !== null;
  const alertLines = model.alertLines;
  const label = editorCopy.editorLabel(detail.title);
  const sourcePane = (
    <section aria-label={editorCopy.sourceHeading} hidden={!wide && tab !== "source"} className="flex min-h-0 min-w-0 flex-1 flex-col gap-space-xs">
      <h2 className={cn("m-0 font-head text-label text-text", !wide && "sr-only")}>{editorCopy.sourceHeading}</h2>
      <div className="min-h-0 flex-1 overflow-hidden rounded-lg border border-border-control bg-surface">
        <CodeEditor value={model.initial.text} docKey={model.initial.key} shape={model.shape} readOnly={readOnly} label={label} onChange={model.onChange} autoFocus />
      </div>
    </section>
  );
  const previewPane = (
    <section aria-label={editorCopy.previewHeading} hidden={!wide && tab !== "preview"} className="flex min-h-0 min-w-0 flex-1 flex-col gap-space-xs">
      <div className="flex flex-wrap items-baseline gap-space-md">
        <h2 className={cn("m-0 font-head text-label text-text", !wide && "sr-only")}>{editorCopy.previewHeading}</h2>
        <span className="text-caption text-text-muted">{editorCopy.previewNote}</span>
      </div>
      <div className="min-h-0 flex-1">
        <PreviewFrame format={detail.format} text={model.content} />
      </div>
    </section>
  );

  return (
    <div className="flex h-full min-h-[560px] min-w-0 flex-col gap-space-sm p-space-base md:px-space-lg">
      <div className="flex flex-wrap items-center gap-space-base">
        {back}
        <Crumbs orgId={org.id} folderId={detail.folder.id} title={detail.title} />
      </div>

      <div className="flex flex-wrap items-center gap-x-space-base gap-y-space-sm">
        {title}
        <div className="flex items-center text-caption text-text-secondary">
          <span>{editorCopy.scope(model.scopeLabel)}</span>
          {model.isFirstSave ? (
            <>
              <span aria-hidden="true" className="mx-space-xs">
                ·
              </span>
              <Button variant="ghost" className="px-space-sm" onClick={model.changeScope}>
                {editorCopy.scopeChange}
              </Button>
            </>
          ) : null}
        </div>
        <div className="ml-auto flex max-w-full flex-col items-end gap-space-sm">
          {/* 저장·임시 저장 거절 알림은 저장 단추 바로 위다(SB-KH-S09-1440-states ③). 입력은 그대로 남는다. */}
          {alertLines ? (
            <InlineAlert variant="danger" title={alertLines[0]} className="w-full min-w-72 max-w-md">
              {alertLines[1]}
            </InlineAlert>
          ) : null}
          <div className="flex items-center gap-space-sm">
            <Button variant="secondary" onClick={() => void model.close()}>
              <Icon name="x" />
              {editorCopy.close}
            </Button>
            {editing ? (
              <Button ref={saveButton} busy={model.saving} onClick={() => void model.save()}>
                {model.saving ? editorCopy.saving : editorCopy.save}
              </Button>
            ) : null}
          </div>
        </div>
      </div>

      {showNotice ? (
        <InlineAlert variant="info" title={model.notice!} className="max-w-prose" />
      ) : null}
      {model.savedVersion !== null ? (
        <InlineAlert variant="success" title={editorCopy.saved(model.savedVersion)[0]} className="max-w-prose">
          {editorCopy.saved(model.savedVersion)[1]}
        </InlineAlert>
      ) : null}
      {lockBand ? (
        <div role="status" className="flex flex-wrap items-center gap-space-md rounded-md bg-info-bg px-3.5 py-3 text-info-text">
          <Icon name="info" size="lg" />
          <span>{editorCopy.lock.heldBy(model.holderName ?? "")}</span>
          {model.canTake ? (
            <Button variant="secondary" busy={model.takingLease} onClick={() => void model.takeLease()}>
              {editorCopy.lock.start}
            </Button>
          ) : null}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-x-space-lg gap-y-space-xs">
        {model.mode !== "locked" ? <StatusLine state={model.autosave} lost={model.mode === "lost"} onRetry={model.retryAutosave} /> : null}
        {model.mode === "lost" && !lockBand && model.canTake ? (
          <Button variant="secondary" busy={model.takingLease} onClick={() => void model.takeLease()}>
            {editorCopy.lock.start}
          </Button>
        ) : null}
        <div className="flex flex-wrap items-center gap-x-space-lg gap-y-space-xs">
          {detail.lifecycle === "DRAFT" ? (
            <span className="text-body text-text-secondary">{editorCopy.unsavedDocument}</span>
          ) : (
            <DocStatus kind="active" version={detail.active_version?.version_no ?? null} />
          )}
          {detail.target_job ? <DocStatus kind="job" version={detail.target_job.version_no} state={detail.target_job.status} /> : null}
        </div>
        {model.hasCopy && !model.previous ? (
          <Button variant="ghost" onClick={model.openPrevious}>
            {editorCopy.previousPanel.open}
          </Button>
        ) : null}
      </div>

      {!wide ? (
        <div role="tablist" aria-label={editorCopy.tabsLabel} className="flex gap-space-xs border-b border-border">
          {(["source", "preview"] as const).map((id) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`${tabsId}-${id}`}
              aria-selected={tab === id}
              onClick={() => setTab(id)}
              className={cn(
                "min-h-touch-target cursor-pointer border-0 border-b-2 bg-transparent px-space-md text-body",
                tab === id ? "border-text font-medium text-text" : "border-transparent text-text-secondary hover:text-text",
              )}
            >
              {id === "source" ? editorCopy.sourceHeading : editorCopy.previewHeading}
            </button>
          ))}
        </div>
      ) : null}

      <div className="flex min-h-0 flex-1 gap-space-base">
        <div className={cn("flex min-h-0 min-w-0 flex-1 gap-space-base", wide ? "flex-row" : "flex-col")}>
          {sourcePane}
          {previewPane}
        </div>
        {model.previous ? <PreviousPanelView panel={model.previous} onClose={model.closePrevious} /> : null}
      </div>

      <ScopeDialog state={model.scopeDialog} options={model.scopeOptions} choice={model.choice} onChoose={model.setChoice} onConfirm={() => void model.confirmScope()} onCancel={model.cancelScope} />
      <ConflictDialog conflict={model.conflict} onConvert={() => void model.convert()} onKeep={model.closeConflict} onViewPrevious={model.openPrevious} />
      <Dialog
        open={model.leave !== null}
        onClose={model.stayEditing}
        title={editorCopy.leave.title}
        actions={
          <>
            <Button variant="secondary" onClick={model.stayEditing}>
              {editorCopy.leave.stay}
            </Button>
            <Button variant="danger" onClick={model.confirmLeave}>
              {editorCopy.leave.leave}
            </Button>
          </>
        }
      >
        {editorCopy.leave.body}
      </Dialog>
    </div>
  );
}
