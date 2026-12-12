"use client";

import Link from "next/link";
import { useState } from "react";
import { useOrg } from "@/components/app-shell/org-shell";
import { formatOfName } from "@/components/explorer/tree-model";
import { useExplorer } from "@/components/explorer/use-explorer";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { ProgressBar } from "@/components/ui/progress-bar";
import { documentPath } from "@/lib/routes";
import { FillButton } from "./fill-button";
import { failureText, sendErrorLines, uploadCopy } from "./copy";
import type { SkippedPlan } from "./plan";
import { trayView } from "./tray-state";
import { SkippedList } from "./upload-dialog";
import { useUploads } from "./use-uploads";
import type { UploadBatch } from "./upload-manager";

function progressLabel(batch: UploadBatch, view: ReturnType<typeof trayView>): string {
  if (view.phase === "sending" || view.phase === "cancelled") return uploadCopy.tray.sending(batch.label, view.sent, view.total);
  if (view.phase === "indexing") return uploadCopy.tray.indexing(batch.label, view.done, view.total);
  return uploadCopy.tray.finished(batch.label, view.done, view.total);
}

function BatchTray({ batch, compact }: { batch: UploadBatch; compact: boolean }) {
  const uploads = useUploads();
  const { org } = useOrg();
  const { formats } = useExplorer();
  const view = trayView(batch);
  const [expanded, setExpanded] = useState(!compact);
  const [skippedOpen, setSkippedOpen] = useState(false);
  const running = view.phase === "sending" || view.phase === "indexing";
  const failureCount = view.failedJobs.length + view.sendFailed.length;
  const failure = uploads.trayFailure?.batchId === batch.id ? uploads.trayFailure : null;
  // 서버는 빈 파일(0바이트)을 FILE_UNSUPPORTED_TYPE으로 묶어 준다. 지원하는 확장자인데 "지원하지 않는 형식"이면 빈 파일이다.
  const skippedPlans: SkippedPlan[] = batch.skipped.map((item) => {
    const name = item.relative_path.split("/").at(-1) ?? "";
    const extension = name.includes(".") ? name.slice(name.lastIndexOf(".")).toLowerCase() : "";
    const empty = item.reason === "FILE_UNSUPPORTED_TYPE" && uploads.supportedExtensions.includes(extension);
    return { relativePath: item.relative_path, reason: empty ? "FILE_EMPTY" : item.reason, limitMb: uploads.limitMbOf(item.relative_path) ?? undefined };
  });
  const titleId = `tray-title-${batch.id}`;

  // 768 미만 메뉴 서랍: 접힌 한 줄("올리는 중 7/12" + 막대). 펼치면 큰 화면과 같은 상태(세부 확정 16).
  if (!expanded) {
    return (
      <div role="group" aria-label={uploadCopy.tray.label} className="flex flex-col gap-space-xs rounded-md border border-border p-space-sm">
        <button
          type="button"
          aria-expanded={false}
          aria-label={uploadCopy.tray.expand}
          onClick={() => setExpanded(true)}
          className="flex min-h-touch-target w-full cursor-pointer items-center justify-between gap-space-sm border-0 bg-transparent p-0 text-left text-body text-text"
        >
          <span>{`${view.title} ${view.count}/${view.total}`}</span>
          <Icon name="chevron-down" />
        </button>
        <div aria-hidden="true" className="h-2 overflow-hidden bg-surface-muted">
          <div className="h-full bg-slate motion-safe:transition-[width] motion-safe:duration-150 motion-safe:ease-ui-out" style={{ width: `${view.percent}%` }} />
        </div>
      </div>
    );
  }

  return (
    <div role="group" aria-labelledby={titleId} className="flex flex-col gap-space-sm rounded-md border border-border bg-surface p-space-sm">
      <div className="flex items-center justify-between gap-space-sm">
        <h3 id={titleId} className="m-0 text-label text-text">
          {view.title}
        </h3>
        <span className="flex gap-space-xs">
          {compact ? (
            <Button variant="ghost" size="icon" aria-label={uploadCopy.tray.collapse} onClick={() => setExpanded(false)}>
              <Icon name="chevron-down" className="rotate-180" />
            </Button>
          ) : null}
          {!running ? (
            <Button variant="ghost" size="icon" aria-label={uploadCopy.tray.close} onClick={() => uploads.dismiss(batch.id)}>
              <Icon name="x" />
            </Button>
          ) : null}
        </span>
      </div>

      {batch.loadFailed ? (
        <div className="flex flex-col items-start gap-space-sm">
          <p role="alert" className="m-0 text-danger-text">
            {uploadCopy.tray.loadFailed}
          </p>
          <Button variant="secondary" onClick={uploads.retryLoad}>
            다시 시도
          </Button>
        </div>
      ) : (
        <>
          {view.total > 0 ? <ProgressBar label={progressLabel(batch, view)} value={view.percent} /> : <p className="m-0 text-body text-text">{batch.label}</p>}

          {view.phase === "sending" ? <p className="m-0 text-caption text-text-secondary">{uploadCopy.tray.sendLine(view.sent, view.remaining)}</p> : null}
          {view.phase === "indexing" ? <p className="m-0 text-caption text-text-secondary">{uploadCopy.tray.indexLine(view.sent, view.done, view.inProgress)}</p> : null}
          {view.phase === "cancelled" ? (
            <div className="flex flex-col gap-space-xs">
              <strong className="font-medium text-text">{uploadCopy.tray.cancelledTitle}</strong>
              <p className="m-0 text-caption text-text-secondary">{uploadCopy.tray.cancelledLine(view.sent, view.notUploaded)}</p>
            </div>
          ) : null}
          {view.phase === "settled" && view.allDone ? (
            <p className="m-0 flex items-center gap-1.5 text-body text-success">
              <Icon name="circle-check" />
              {uploadCopy.tray.allDone(view.done)}
            </p>
          ) : null}
          {view.phase === "settled" && !view.allDone && view.done > 0 ? <p className="m-0 text-caption text-text-secondary">{uploadCopy.tray.allDone(view.done)}</p> : null}

          {failureCount > 0 ? (
            <div className="flex flex-col gap-space-xs">
              <p className="m-0 flex items-center gap-1.5 text-body font-medium text-danger-text">
                <Icon name="circle-x" />
                {uploadCopy.tray.failedLine(failureCount)}
              </p>
              <ul className="m-0 flex list-none flex-col gap-space-sm p-0">
                {view.failedJobs.map((row) => {
                  const text = row.failure ? failureText(row.failure) : failureText({ code: "INTERNAL_ERROR", next_action: "RETRY" });
                  return (
                    <li key={row.documentId} className="flex flex-col gap-0.5 text-caption">
                      <span className="break-words text-text">{row.title}</span>
                      <span className="text-text-secondary">{text.cause}</span>
                      <Link href={documentPath(org.id, row.documentId)} className="inline-flex min-h-touch-target items-center text-primary underline underline-offset-2">
                        {uploadCopy.tray.detail}
                        <span className="sr-only">{` ${row.title}`}</span>
                      </Link>
                    </li>
                  );
                })}
                {view.sendFailed.map((row) => (
                  <li key={row.documentId} className="flex flex-col gap-0.5 text-caption">
                    <span className="break-words text-text">{row.title}</span>
                    {sendErrorLines(row.sendError, { supportedExtensions: uploads.supportedExtensions, limitMb: uploads.limitMbOf, fileName: row.title }).map((line) => (
                      <span key={line} className="text-text-secondary">
                        {line}
                      </span>
                    ))}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {view.waiting.length > 0 || view.expired.length > 0 ? (
            <ul className="m-0 flex list-none flex-col gap-space-sm p-0">
              {view.waiting.map((row) => (
                <li key={row.documentId} className="flex flex-col items-start gap-space-xs text-caption">
                  <span className="break-words text-text">{`${row.title} · ${uploadCopy.tray.waiting}`}</span>
                  <FillButton document={{ id: row.documentId, title: row.title, format: formatOfName(row.title, formats)?.format ?? "", folderId: batch.targetFolderId }} name={row.title} />
                </li>
              ))}
              {view.expired.map((row) => (
                <li key={row.documentId} className="text-caption">
                  <span className="break-words text-text">{`${row.title} · ${uploadCopy.tray.expired}`}</span>
                </li>
              ))}
            </ul>
          ) : null}

          {batch.skipped.length > 0 ? (
            <div className="flex flex-col gap-space-xs">
              <button
                type="button"
                aria-expanded={skippedOpen}
                onClick={() => setSkippedOpen((value) => !value)}
                className="inline-flex min-h-touch-target w-fit cursor-pointer items-center gap-space-xs border-0 bg-transparent p-0 text-body text-text"
              >
                {uploadCopy.tray.skipped(batch.skipped.length)}
                <Icon name="chevron-down" className={skippedOpen ? "rotate-180" : ""} />
              </button>
              {skippedOpen ? <SkippedList skipped={skippedPlans} extensions={[]} supported={uploads.supportedExtensions} /> : null}
            </div>
          ) : null}

          {failure ? (
            <InlineAlert variant="danger" title={failure.lines[0]}>
              {failure.lines[1]}
            </InlineAlert>
          ) : null}

          <div className="flex flex-wrap gap-space-sm">
            {view.phase === "sending" && !batch.standalone ? (
              <Button variant="secondary" className="w-full" busy={view.cancelling} onClick={() => void uploads.cancelRemaining(batch.id)}>
                {uploadCopy.tray.cancelRemaining}
              </Button>
            ) : null}
            {view.canResend && view.phase !== "sending" ? (
              <Button variant="secondary" className="w-full" onClick={() => uploads.resendFailed(batch.id)}>
                {uploadCopy.tray.resendFailed}
              </Button>
            ) : null}
          </div>
        </>
      )}
    </div>
  );
}

/** 올리기 트레이(DR36, DR43): 묶음마다 하나. 트리 아래에 놓이고, 768 미만 메뉴 서랍에서는 접힌 한 줄이다. */
export function UploadTray({ compact = false }: { compact?: boolean }) {
  const uploads = useUploads();
  if (!uploads.canUpload || uploads.batches.length === 0) return null;
  return (
    <section aria-label={uploadCopy.tray.label} className="flex max-h-[45%] flex-col gap-space-sm overflow-y-auto border-t border-border p-space-sm">
      {uploads.batches.map((batch) => (
        <BatchTray key={batch.id} batch={batch} compact={compact} />
      ))}
    </section>
  );
}
