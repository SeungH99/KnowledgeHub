"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { useOrg } from "@/components/app-shell/org-shell";
import { RestrictedScreen } from "@/components/admin/restricted-screen";
import { copy as explorerCopy } from "@/components/explorer/copy";
import { failureText, sendErrorLines, uploadCopy } from "@/components/upload/copy";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { DocStatus } from "@/components/ui/doc-status";
import { FORMAT_ICON_NAMES, FormatIcon, Icon, type FormatIconKey } from "@/components/ui/icon";
import { InlineAlert, StatePanel } from "@/components/ui/inline-alert";
import { ProgressBar } from "@/components/ui/progress-bar";
import { Skeleton } from "@/components/ui/skeleton";
import { usePolling } from "@/hooks/use-polling";
import { ApiError } from "@/lib/api/client";
import { deleteDocument, fetchDocument, reindexDocument, replaceDocumentFile, retryJob, type DocumentDetail } from "@/lib/api/documents";
import { retryHint } from "@/lib/api/failure";
import { findFolderChain } from "@/lib/api/folder-path";
import { WriteIntent } from "@/lib/api/idempotency";
import { fetchFormats, type FormatItem } from "@/lib/api/library";
import { documentsPath } from "@/lib/routes";
import { detailCopy } from "./copy";

// KH-S05 문서 상세와 작업 상태(관리자 전용). 권한은 서버가 요청마다 판정하고, 여기는 역할로 화면을 막고 서버가 거절하면 중립 안내를 보인다.

type Load = { status: "loading" } | { status: "ready"; document: DocumentDetail; stale: boolean } | { status: "unavailable" } | { status: "error"; error: unknown };

const iconKey = (format: string): FormatIconKey => ((FORMAT_ICON_NAMES as string[]).includes(format) ? (format as FormatIconKey) : "txt");
const time = (iso: string | null) => (iso ? new Intl.DateTimeFormat("sv-SE", { dateStyle: "short", timeStyle: "short" }).format(new Date(iso)) : "");
const extensionOf = (name: string) => (name.includes(".") ? name.slice(name.lastIndexOf(".")).toLowerCase() : "");
const MIB = 1024 * 1024;
const sizeText = (bytes: number) => (bytes >= MIB ? `${(bytes / MIB).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`);

function Lines({ lines }: { lines: string[] }) {
  return (
    <>
      {lines.map((line) => (
        <span key={line} className="block">
          {line}
        </span>
      ))}
    </>
  );
}

export function DocumentDetailScreen({ documentId }: { documentId: string }) {
  const { org } = useOrg();
  if (org.role !== "ADMIN") return <RestrictedScreen role={org.role === "DEMO" ? "DEMO" : "MEMBER"} orgId={org.id} />;
  return <AdminDocumentDetail documentId={documentId} />;
}

function AdminDocumentDetail({ documentId }: { documentId: string }) {
  const { org } = useOrg();
  const router = useRouter();
  const orgId = org.id;
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [folderPath, setFolderPath] = useState<string | null>(null);
  const [formats, setFormats] = useState<FormatItem[]>([]);
  const [announcement, setAnnouncement] = useState("");
  const [actionFailure, setActionFailure] = useState<string[] | null>(null);
  const [busyAction, setBusyAction] = useState<"retry" | "reindex" | "replace" | null>(null);
  const [picked, setPicked] = useState<{ file: File; error: string | null } | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<{ failure: string[] | null; busy: boolean } | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const focused = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  const deleteOpener = useRef<HTMLButtonElement>(null);
  const reasonId = useId();
  const intents = useRef({ retry: new WriteIntent(), reindex: new WriteIntent(), replace: new WriteIntent(), remove: new WriteIntent() });
  const lastStatus = useRef<{ id: string; status: string } | null>(null);

  async function read(): Promise<void> {
    try {
      const document = await fetchDocument(orgId, documentId);
      setLoad({ status: "ready", document, stale: false });
    } catch (error) {
      if (error instanceof ApiError && (error.status === 404 || error.status === 403)) setLoad({ status: "unavailable" });
      else setLoad((previous) => (previous.status === "ready" ? { ...previous, stale: true } : { status: "error", error }));
    }
  }

  useEffect(() => {
    focused.current = false;
    setLoad({ status: "loading" });
    setFolderPath(null);
    void read();
    fetchFormats(orgId).then(setFormats, () => setFormats([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, documentId]);

  const document = load.status === "ready" ? load.document : null;
  const folderId = document?.folder.id;
  const folderName = document?.folder.name ?? null;
  useEffect(() => {
    if (!folderId) return;
    const controller = new AbortController();
    findFolderChain(orgId, folderId, controller.signal).then(
      (found) => {
        if (!found) return setFolderPath(folderName);
        const names = found.chain.map((folder) => folder.name);
        setFolderPath((names.length > 1 ? names.slice(1) : names).join(" / "));
      },
      () => setFolderPath(folderName),
    );
    return () => controller.abort();
  }, [orgId, folderId, folderName]);

  useEffect(() => {
    if (load.status === "ready" && !focused.current) {
      focused.current = true;
      heading.current?.focus();
    }
  });

  const job = document?.target_job ?? null;
  const live = job?.status === "QUEUED" || job?.status === "RUNNING";
  usePolling(read, load.status === "ready" && live);

  // 작업이 끝났음을 한 번 알린다(polite). 실패는 아래 알림 띠가 스스로 알린다.
  useEffect(() => {
    const before = lastStatus.current;
    if (before && job && before.id === job.id && (before.status === "QUEUED" || before.status === "RUNNING") && job.status === "READY") setAnnouncement(detailCopy.announce.done(job.version_no));
    lastStatus.current = job ? { id: job.id, status: job.status } : null;
  }, [job]);

  if (load.status === "loading") {
    return (
      <div role="status" aria-label={detailCopy.loading} className="flex flex-col gap-space-md p-space-base md:p-space-lg">
        <Skeleton className="h-6 w-1/3" />
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="h-16 w-full" />
      </div>
    );
  }
  if (load.status === "unavailable") {
    return (
      <div className="p-space-base md:p-space-lg">
        <StatePanel
          title={detailCopy.unavailable.title}
          action={
            <Link href={documentsPath(orgId)} className="inline-flex min-h-touch-target items-center text-primary underline underline-offset-2">
              {detailCopy.back}
            </Link>
          }
        >
          {detailCopy.unavailable.body}
        </StatePanel>
      </div>
    );
  }
  if (load.status === "error" || !document) {
    return (
      <div className="flex max-w-answer-max flex-col items-start gap-space-md p-space-base md:p-space-lg">
        <InlineAlert variant="danger" title={detailCopy.loadFailed}>
          {retryHint(load.status === "error" ? load.error : null)}
        </InlineAlert>
        <Button
          variant="secondary"
          onClick={() => {
            setLoad({ status: "loading" });
            void read();
          }}
        >
          <Icon name="rotate-cw" />
          {explorerCopy.retry}
        </Button>
      </div>
    );
  }

  const failure = job?.status === "FAILED" ? job.failure : null;
  const text = failure ? failureText(failure) : null;
  const hasActive = document.active_version !== null;
  const scope = document.visibility.type === "ORG" ? detailCopy.scopeOrg : document.visibility.departments.map((department) => department.name).join(", ") || detailCopy.scopeDepartments;
  const readyDocument = document.lifecycle === "READY";
  const primary: "replace" | "retry" | "none" = !readyDocument || live ? "none" : failure ? (text?.action === "retry" ? "retry" : text?.action === "replace" ? "replace" : "none") : "replace";
  const showReplace = readyDocument && (!failure || text?.action !== "contact");
  const showReindex = readyDocument && hasActive;
  const busyReason = live && job ? detailCopy.busyReason(job.version_no) : null;

  function guard(action: () => void) {
    return () => {
      if (live) return;
      action();
    };
  }

  async function run(kind: "retry" | "reindex", send: (key: string) => Promise<unknown>, failedLine: string) {
    setActionFailure(null);
    setBusyAction(kind);
    try {
      await intents.current[kind].run(documentId, send);
      await read();
    } catch (error) {
      setActionFailure([failedLine, retryHint(error)]);
    } finally {
      setBusyAction(null);
    }
  }

  function choose(file: File) {
    setActionFailure(null);
    const format = formats.find((item) => item.extensions.includes(extensionOf(file.name)))?.format;
    // 형식 표를 받았으면 보내기 전에 거절한다(서버도 FORMAT_MISMATCH로 거절한다, 확장 D54). 어떤 형식도 아니면 지원하지 않는 형식이고, 다른 형식이면 형식 불일치다.
    const error =
      formats.length === 0 || format === document!.format
        ? null
        : format === undefined
          ? uploadCopy.skipReason.unsupported(formats.flatMap((item) => item.extensions))
          : uploadCopy.sendError.formatMismatch;
    setPicked({ file, error });
  }

  async function sendReplacement() {
    if (!picked || picked.error) return;
    setActionFailure(null);
    setBusyAction("replace");
    setProgress(0);
    const { file } = picked;
    try {
      await intents.current.replace.run(`${file.name}:${file.size}:${file.lastModified}`, (key) => replaceDocumentFile(orgId, documentId, file, key, { onProgress: (fraction) => setProgress(Math.round(fraction * 100)) }));
      setPicked(null);
      await read();
    } catch (error) {
      if (error instanceof ApiError && ["FORMAT_MISMATCH", "FILE_TOO_LARGE", "PDF_TOO_LARGE", "PDF_ENCRYPTED", "LIMIT_EXCEEDED", "FILE_UNSUPPORTED_TYPE", "PDF_UNSUPPORTED_TYPE"].includes(error.code)) {
        setPicked({ file, error: sendErrorLines(error, { supportedExtensions: formats.flatMap((item) => item.extensions), limitMb: () => (formats.find((item) => item.format === document!.format)?.max_bytes ?? 0) / MIB || null, fileName: file.name })[0] });
      } else setActionFailure([uploadCopy.failed.replace, retryHint(error)]);
    } finally {
      setBusyAction(null);
      setProgress(null);
    }
  }

  async function remove() {
    setConfirmDelete({ failure: null, busy: true });
    try {
      await intents.current.remove.run(documentId, (key) => deleteDocument(orgId, documentId, key));
    } catch (error) {
      setConfirmDelete({ failure: [uploadCopy.failed.remove, retryHint(error)], busy: false });
      return;
    }
    router.push(`${documentsPath(orgId)}?folder=${document!.folder.id}`);
  }

  const aria = (label: string) => ({ "aria-disabled": live ? true : undefined, "aria-describedby": live ? reasonId : undefined, title: undefined, "aria-label": label });
  const disabledClass = live ? "opacity-45 cursor-not-allowed" : "";

  return (
    <div className="flex max-w-answer-max flex-col gap-space-lg p-space-base md:p-space-lg">
      <p role="status" className="sr-only">
        {announcement}
      </p>
      <Link href={`${documentsPath(orgId)}?folder=${document.folder.id}`} className="inline-flex min-h-touch-target w-fit items-center gap-space-xs text-body text-primary underline underline-offset-2">
        <span aria-hidden="true">←</span>
        {detailCopy.back}
      </Link>

      <header className="flex flex-col gap-space-xs">
        <h1 ref={heading} tabIndex={-1} className="m-0 flex items-center gap-space-sm font-head text-heading text-text outline-none">
          <FormatIcon format={iconKey(document.format)} />
          <span className="min-w-0 break-words">{document.title}</span>
        </h1>
        <p className="m-0 text-caption text-text-secondary">
          <span>{folderPath ?? document.folder.name ?? ""}</span> · <span>{detailCopy.scope(scope)}</span>
        </p>
      </header>

      <section aria-label={detailCopy.status.label} className="flex flex-col gap-space-md">
        <dl className="m-0 grid grid-cols-[max-content_1fr] gap-x-space-lg gap-y-space-sm text-body">
          <dt className="text-label text-text">{detailCopy.status.active}</dt>
          <dd className="m-0">
            {document.lifecycle === "DRAFT" ? (
              <span className="text-text-secondary">{detailCopy.lifecycle.draft}</span>
            ) : document.lifecycle === "UPLOAD_PENDING" ? (
              <span className="text-text-secondary">{detailCopy.lifecycle.pending}</span>
            ) : (
              <DocStatus kind="active" version={document.active_version?.version_no ?? null} />
            )}
          </dd>
          {job ? (
            <>
              <dt className="text-label text-text">{detailCopy.status.job}</dt>
              <dd className="m-0">
                <DocStatus kind="job" version={job.version_no} state={job.status} />
              </dd>
              <dt className="text-label text-text">{detailCopy.status.recent}</dt>
              <dd className="m-0 text-text-secondary tabular-nums">{`${job.id.slice(0, 8)} · ${time(job.finished_at ?? job.queued_at)}`}</dd>
            </>
          ) : null}
        </dl>
        {load.stale ? (
          <div className="flex flex-col items-start gap-space-sm">
            <p className="m-0 text-body text-text-secondary">{explorerCopy.statusFailed}</p>
            <Button variant="secondary" onClick={() => void read()}>
              {explorerCopy.recheck}
            </Button>
          </div>
        ) : null}
      </section>

      {failure && job && text ? (
        <InlineAlert variant="danger" title={detailCopy.failure.title(job.version_no)}>
          <Lines lines={[detailCopy.failure.cause(text.cause), hasActive ? detailCopy.failure.stillSearching(document.active_version!.version_no) : detailCopy.failure.nothingSearching]} />
        </InlineAlert>
      ) : null}

      {readyDocument ? (
        <section aria-label={detailCopy.actions.label} className="flex flex-col gap-space-md">
          <div className="flex flex-wrap items-center gap-space-md">
            {primary === "retry" && job ? (
              <Button busy={busyAction === "retry"} onClick={guard(() => void run("retry", (key) => retryJob(orgId, job.id, key), uploadCopy.failed.retry))}>
                <Icon name="rotate-cw" />
                {detailCopy.actions.retry}
              </Button>
            ) : null}
            {showReplace ? (
              <Button
                variant={primary === "replace" ? "primary" : "secondary"}
                className={disabledClass}
                {...aria(detailCopy.actions.replace)}
                onClick={guard(() => input.current?.click())}
              >
                <Icon name="upload" />
                {detailCopy.actions.replace}
              </Button>
            ) : null}
            {showReindex ? (
              <Button variant="secondary" className={disabledClass} busy={busyAction === "reindex"} {...aria(detailCopy.actions.reindex)} onClick={guard(() => void run("reindex", (key) => reindexDocument(orgId, documentId, key), uploadCopy.failed.reindex))}>
                {detailCopy.actions.reindex}
              </Button>
            ) : null}
            {text && primary !== "none" && text.todo ? <span className="text-body text-text-secondary">{text.todo}</span> : null}
            {text && text.action === "contact" ? <span className="text-body text-text-secondary">{text.todo}</span> : null}
          </div>
          {busyReason ? (
            <p id={reasonId} className="m-0 text-caption text-text-secondary">
              {busyReason}
            </p>
          ) : null}
          <input
            ref={input}
            type="file"
            hidden
            tabIndex={-1}
            data-testid="replace-input"
            aria-label={detailCopy.actions.newFile}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) choose(file);
              event.target.value = "";
            }}
          />
          {picked ? (
            <div className="flex max-w-prose flex-col gap-space-sm">
              <div className="flex flex-col gap-1.5">
                <span className="text-label text-text">{detailCopy.actions.newFile}</span>
                <div className="flex flex-wrap items-center gap-space-md">
                  <span className={`break-words text-body text-text ${picked.error ? "border-b border-danger-text" : ""}`}>{picked.file.name}</span>
                  <span className="text-caption text-text-muted tabular-nums">{sizeText(picked.file.size)}</span>
                </div>
                {picked.error ? (
                  <p role="alert" className="m-0 flex items-start gap-1.5 text-caption text-danger-text">
                    <Icon name="triangle-alert" />
                    {picked.error}
                  </p>
                ) : null}
              </div>
              {progress !== null ? <ProgressBar label={detailCopy.actions.transfer} value={progress} /> : null}
              <div>
                <Button busy={busyAction === "replace"} disabled={Boolean(picked.error)} onClick={() => void sendReplacement()}>
                  {detailCopy.actions.send}
                </Button>
              </div>
            </div>
          ) : null}
          {actionFailure ? (
            <InlineAlert variant="danger" title={actionFailure[0]}>
              {actionFailure[1]}
            </InlineAlert>
          ) : null}
        </section>
      ) : null}

      {readyDocument ? (
        <section aria-labelledby="danger-zone" className="flex flex-col gap-space-sm border-t border-border pt-space-lg">
          <h2 id="danger-zone" className="m-0 text-label text-text">
            {detailCopy.danger.title}
          </h2>
          <div>
            <Button ref={deleteOpener} variant="danger" onClick={() => setConfirmDelete({ failure: null, busy: false })}>
              <Icon name="trash-2" />
              {detailCopy.danger.delete}
            </Button>
          </div>
        </section>
      ) : null}

      <Dialog
        open={confirmDelete !== null}
        onClose={() => !confirmDelete?.busy && setConfirmDelete(null)}
        title={detailCopy.deleteDialog.title(document.title)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setConfirmDelete(null)} disabled={confirmDelete?.busy}>
              {detailCopy.deleteDialog.cancel}
            </Button>
            <Button variant="danger" busy={confirmDelete?.busy} onClick={() => void remove()}>
              {detailCopy.deleteDialog.confirm}
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-space-md">
          <p className="m-0">{detailCopy.deleteDialog.body}</p>
          {confirmDelete?.failure ? (
            <InlineAlert variant="danger" title={confirmDelete.failure[0]}>
              {confirmDelete.failure[1]}
            </InlineAlert>
          ) : null}
        </div>
      </Dialog>
    </div>
  );
}
