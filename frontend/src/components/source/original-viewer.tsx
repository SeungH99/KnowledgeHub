"use client";

import { useEffect, useRef, useState, type RefObject } from "react";
import { PdfPage } from "@/components/pdf/pdf-page";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Skeleton } from "@/components/ui/skeleton";
import type { ChunkDetail } from "@/lib/api/viewer";
import { locatorPage } from "@/lib/locator";
import { bboxFromLocator, type Bbox } from "@/lib/pdf/highlight";
import { openPdf, type PdfDocumentHandle } from "@/lib/pdf/pdf-document";
import { isPdfRefusal } from "@/lib/pdf/pdf-errors";
import { sourceCopy } from "./copy";

type Props = {
  chunk: ChunkDetail;
  onBack: () => void;
  /** 원문 범위 요청이 거절됐다(권한 철회). 패널이 근거를 가린다. */
  onRefused: () => void;
  /** 그 밖의 실패. 패널이 근거 문단은 두고 [원문 다시 시도]를 보인다. */
  onFailed: () => void;
};

/** 인용된 쪽의 bbox들(DR33): 인용한 쪽에 있는 블록만 그린다. bbox가 없으면 강조 없이 쪽만 연다. */
export function highlightsOnPage(chunk: ChunkDetail, page: number): Bbox[] {
  const found: Bbox[] = [];
  for (const block of chunk.blocks) {
    if (locatorPage(block.locator) !== page) continue;
    const bbox = bboxFromLocator(block.locator);
    if (bbox) found.push(bbox);
  }
  return found;
}

/**
 * [원문 열기](DR22, PDF만): 패널 본문을 대신하는 pdf.js 뷰어. 인용한 쪽을 `file/` 경로의 Range 요청으로 읽고 bbox를 강조한다.
 * 문서 바이트는 pdf.js 워커 메모리에만 있다(Blob·object URL 없음). 닫으면 `destroy()`로 버린다.
 */
export function OriginalViewer({ chunk, onBack, onRefused, onFailed }: Props) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [doc, setDoc] = useState<PdfDocumentHandle | null>(null);
  const page = locatorPage(chunk.locator) ?? 1;
  const latest = useRef({ onRefused, onFailed });
  latest.current = { onRefused, onFailed };

  useEffect(() => heading.current?.focus(), []);

  useEffect(() => {
    const controller = new AbortController();
    let opened: PdfDocumentHandle | null = null;
    openPdf(chunk.file_url, controller.signal).then(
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
        else latest.current.onFailed();
      },
    );
    return () => {
      controller.abort();
      setDoc(null);
      if (opened) void opened.destroy();
    };
  }, [chunk.file_url]);

  return (
    <div className="flex flex-col gap-space-md">
      <div className="flex items-center gap-space-sm">
        <Button variant="ghost" onClick={onBack} className="pr-space-md pl-space-sm">
          <Icon name="chevron-left" />
          {sourceCopy.backToEvidence}
        </Button>
        <h3 ref={heading} tabIndex={-1} className="m-0 text-label text-text-muted outline-none tabular-nums">
          {sourceCopy.originalHeading(page)}
        </h3>
      </div>
      {doc ? (
        <PdfPage
          doc={doc}
          pageNumber={page}
          capHeight
          highlights={highlightsOnPage(chunk, page)}
          label={sourceCopy.originalPageLabel(chunk.document.title, page)}
          highlightLabel={sourceCopy.highlightLabel}
          onRefused={() => latest.current.onRefused()}
          onFailed={() => latest.current.onFailed()}
        />
      ) : (
        <div aria-busy="true" aria-label={sourceCopy.loadingOriginal} className="flex flex-col gap-space-sm rounded-md border border-border p-space-base">
          <Skeleton className="w-full" />
          <Skeleton className="w-5/6" />
          <Skeleton className="w-full" />
          <Skeleton className="w-2/3" />
        </div>
      )}
    </div>
  );
}
