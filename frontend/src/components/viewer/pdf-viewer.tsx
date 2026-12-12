"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { PdfPage } from "@/components/pdf/pdf-page";
import { viewerCopy } from "@/components/source/copy";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import type { DocumentView } from "@/lib/api/viewer";
import { locatorPage, type Locator } from "@/lib/locator";
import { bboxFromLocator, type Bbox } from "@/lib/pdf/highlight";
import { openPdf, type PdfDocumentHandle } from "@/lib/pdf/pdf-document";
import { isPdfRefusal } from "@/lib/pdf/pdf-errors";

type Props = {
  orgId: string;
  view: DocumentView;
  /** 강조할 위치. 비어 있으면 1쪽에서 강조 없이 열린다(옛 버전 인용, D67). */
  locators: readonly Locator[];
  onRefused: () => void;
  /** 위치로 이동을 마쳤다(처음 그린 뒤 한 번). 화면이 포커스를 뷰어 제목에 둔다. */
  onPositioned: () => void;
};

/**
 * pdf 뷰어(DR33, 세부 확정 24): pdf.js 전체 문서를 한 쪽씩 보이고 [이전 쪽]/[다음 쪽] + "2 / 6쪽". 인용한 쪽으로 열어 bbox를 강조하고 스크롤한다.
 * 원문은 `content_url`(`file/`, Range)을 pdf.js가 필요한 구간만 읽는다. 닫으면 문서를 버린다.
 */
export function PdfViewer({ view, locators, onRefused, onPositioned }: Props) {
  const [doc, setDoc] = useState<PdfDocumentHandle | null>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const [page, setPage] = useState(() => locatorPage(locators[0]) ?? 1);
  const wrapper = useRef<HTMLDivElement>(null);
  const positioned = useRef(false);
  const latest = useRef({ onRefused, onPositioned });
  latest.current = { onRefused, onPositioned };

  useEffect(() => {
    const controller = new AbortController();
    let opened: PdfDocumentHandle | null = null;
    positioned.current = false;
    setFailed(false);
    openPdf(view.content_url, controller.signal).then(
      (handle) => {
        if (controller.signal.aborted) {
          void handle.destroy();
          return;
        }
        opened = handle;
        setDoc(handle);
      },
      (error: unknown) => {
        if (controller.signal.aborted || (error instanceof DOMException && error.name === "AbortError")) return;
        if (isPdfRefusal(error)) latest.current.onRefused();
        else setFailed(true);
      },
    );
    return () => {
      controller.abort();
      setDoc(null);
      if (opened) void opened.destroy();
    };
  }, [view.content_url, retry]);

  const total = doc?.numPages ?? 0;
  const current = total ? Math.min(Math.max(page, 1), total) : page;
  const highlights = useMemo(() => {
    const found: Bbox[] = [];
    for (const locator of locators) {
      if (locatorPage(locator) !== current) continue;
      const bbox = bboxFromLocator(locator);
      if (bbox) found.push(bbox);
    }
    return found;
  }, [locators, current]);

  if (failed) {
    return (
      <div className="flex flex-col items-start gap-space-md">
        <InlineAlert variant="danger" title={viewerCopy.pdfFailed.title}>
          {viewerCopy.pdfFailed.body}
        </InlineAlert>
        <Button variant="secondary" onClick={() => setRetry((value) => value + 1)}>
          <Icon name="rotate-cw" />
          {viewerCopy.pdfFailed.retry}
        </Button>
      </div>
    );
  }
  if (!doc) {
    return (
      <div aria-busy="true" aria-label={viewerCopy.loadingPdf} className="flex flex-col gap-space-md rounded-md border border-border p-space-lg">
        <Skeleton className="w-1/3" />
        <Skeleton className="w-full" />
        <Skeleton className="w-5/6" />
        <Skeleton className="w-full" />
      </div>
    );
  }

  const atStart = current <= 1;
  const atEnd = current >= total;
  return (
    <div ref={wrapper} className="flex flex-col gap-space-md">
      <div className="flex items-center gap-space-sm">
        <Button variant="ghost" size="icon" aria-label={viewerCopy.previousPage} aria-disabled={atStart || undefined} onClick={() => !atStart && setPage(current - 1)}>
          <Icon name="chevron-left" />
        </Button>
        <span className="min-w-20 text-center text-label text-text-secondary tabular-nums">{viewerCopy.pageOf(current, total)}</span>
        <Button variant="ghost" size="icon" aria-label={viewerCopy.nextPage} aria-disabled={atEnd || undefined} onClick={() => !atEnd && setPage(current + 1)}>
          <Icon name="chevron-right" />
        </Button>
      </div>
      <PdfPage
        doc={doc}
        pageNumber={current}
        highlights={highlights}
        label={viewerCopy.pdfPageLabel(view.document.title, current)}
        highlightLabel={viewerCopy.highlightLabel}
        onRefused={() => latest.current.onRefused()}
        onFailed={() => setFailed(true)}
        onRendered={() => {
          if (positioned.current) return;
          positioned.current = true;
          wrapper.current?.querySelector<HTMLElement>("[data-testid='pdf-highlight']")?.scrollIntoView?.({ block: "center" });
          latest.current.onPositioned();
        }}
      />
    </div>
  );
}
