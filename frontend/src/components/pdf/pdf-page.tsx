"use client";

import { useEffect, useRef, useState } from "react";
import { highlightRect, type Bbox } from "@/lib/pdf/highlight";
import type { PdfDocumentHandle, RenderedPage } from "@/lib/pdf/pdf-document";
import { cn } from "@/lib/utils";
import { isPdfRefusal } from "@/lib/pdf/pdf-errors";
import { PDF_MIN_SCALE } from "@/lib/pdf/scale";

type Props = {
  doc: PdfDocumentHandle;
  pageNumber: number;
  /** 근거 문단의 상자들(PDF 좌표). 이 쪽 것만 넘긴다. */
  highlights?: readonly Bbox[];
  /** 쪽 영역의 이름("구매 승인 절차 원문 2쪽"). */
  label: string;
  /** 강조 영역의 읽히는 이름("근거 문단"). */
  highlightLabel: string;
  /** 상자 높이를 화면의 70%로 막는다(옆 패널). 문서 화면은 막지 않고 부모 스크롤 하나만 쓴다. */
  capHeight?: boolean;
  /** 원문 범위 요청이 거절됐다(권한 철회, 삭제, 버전 교체). 화면이 근거를 가린다. */
  onRefused: () => void;
  /** 그 밖의 읽기·그리기 실패. */
  onFailed: (error: unknown) => void;
  /** 쪽이 그려졌다(포커스·스크롤 이동 시점). */
  onRendered?: (rendered: RenderedPage) => void;
};

const FALLBACK_WIDTH = 360;

/**
 * pdf.js 한 쪽(DR22): 캔버스 + 글자 층 + 근거 강조. 글자 층을 켜서 원문을 접근성 트리에 내보낸다(role="img"로 가리지 않는다).
 * 강조는 `citation-passage` 면 + 1px `citation-marker` 테두리(세부 확정 7). 면만으로는 흰 쪽에서 3:1이 안 돼 테두리가 단서다. 면은 곱하기 혼합이라 글자가 가려지지 않는다.
 */
export function PdfPage({ doc, pageNumber, highlights = [], label, highlightLabel, capHeight = false, onRefused, onFailed, onRendered }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const textLayer = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [rendered, setRendered] = useState<RenderedPage | null>(null);
  // 콜백은 렌더마다 바뀔 수 있다. 효과를 다시 돌리면 쪽을 다시 그리므로 ref로 읽는다.
  const latest = useRef({ onRefused, onFailed, onRendered });
  latest.current = { onRefused, onFailed, onRendered };

  useEffect(() => {
    const node = box.current;
    if (!node) return;
    const measure = () => setWidth(Math.floor(node.clientWidth) || FALLBACK_WIDTH);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!width || !canvas.current || !textLayer.current) return;
    const controller = new AbortController();
    setRendered(null);
    doc.renderPage(pageNumber, { canvas: canvas.current, textLayer: textLayer.current }, { fitWidth: width, minScale: PDF_MIN_SCALE }, controller.signal).then(
      (result) => {
        if (controller.signal.aborted) return;
        setRendered(result);
      },
      (error: unknown) => {
        // 쪽을 바꾸거나 닫아 취소한 그리기는 실패가 아니다.
        if (controller.signal.aborted || (error instanceof DOMException && error.name === "AbortError") || (error as { name?: string } | null)?.name === "RenderingCancelledException") return;
        if (isPdfRefusal(error)) latest.current.onRefused();
        else latest.current.onFailed(error);
      },
    );
    return () => controller.abort();
  }, [doc, pageNumber, width]);

  // 강조가 DOM에 들어간 뒤에 첫 강조를 상자 가운데로 스크롤하고 알린다(좁은 패널에서는 쪽이 상자보다 커서 스크롤이 필요하다).
  useEffect(() => {
    if (!rendered) return;
    const mark = box.current?.querySelector<HTMLElement>("[data-testid='pdf-highlight']");
    // 상자보다 넓은 강조는 가운데에 맞추면 양쪽 글자가 잘리므로 왼쪽 끝에 맞춘다(좁은 패널에서 한 줄이 상자보다 길다).
    const wide = (box.current?.clientWidth ?? 0) < (parseFloat(mark?.style.width ?? "0") || 0);
    mark?.scrollIntoView?.({ block: "center", inline: wide ? "start" : "center" });
    latest.current.onRendered?.(rendered);
  }, [rendered]);

  return (
    <div ref={box} role="group" tabIndex={0} aria-label={label} className={cn("w-full overflow-auto rounded-sm border border-border bg-white", capHeight && "max-h-[70dvh]")}>
      <div className="relative" style={rendered ? { width: rendered.width, height: rendered.height } : { minHeight: 120 }}>
        <canvas ref={canvas} aria-hidden="true" className="block" />
        <div ref={textLayer} className="textLayer" />
        {rendered
          ? highlights.map((bbox, index) => {
              const rect = highlightRect(bbox, { width: rendered.naturalWidth, height: rendered.naturalHeight, scale: rendered.scale });
              return (
                <div
                  key={index}
                  data-testid="pdf-highlight"
                  style={{ left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px` }}
                  className="pointer-events-none absolute z-[2] border border-citation-marker bg-citation-passage mix-blend-multiply"
                >
                  <span className="sr-only">{highlightLabel}</span>
                </div>
              );
            })
          : null}
      </div>
    </div>
  );
}
