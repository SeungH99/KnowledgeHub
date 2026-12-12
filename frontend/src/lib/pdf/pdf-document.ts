import type { PDFDocumentLoadingTask, PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import { pageScale } from "./scale";

// pdf.js(pdfjs-dist, Apache-2.0)를 감싼 얇은 층(화면정의서 DR22, API 명세서 5절). 일은 브라우저 안에서만 하므로 라이브러리는 처음 쓸 때 동적으로 읽는다.
// 원문은 `file/` 경로를 `Range`로 읽는다(같은 오리진 세션 쿠키, 서버가 조각마다 판정한다). 자체 호스팅: 워커, CMap, 표준 글꼴, wasm, ICC는 모두
// 같은 오리진 `/pdfjs/`에서 받는다(`scripts/copy-pdfjs-assets.mjs`가 node_modules에서 public으로 복사한다). CDN을 쓰지 않는다.
// 문서 바이트는 pdf.js 워커 메모리에만 있고 Blob·object URL·저장소에 두지 않는다. 닫을 때 `destroy()`로 버린다.

export const PDFJS_BASE = "/pdfjs/";

export type RenderedPage = {
  /** 화면에 그린 크기(CSS px). */
  width: number;
  height: number;
  /** CSS px / pt. */
  scale: number;
  /** 회전이 반영된 쪽의 자연 크기(pt). bbox와 같은 평면이다. */
  naturalWidth: number;
  naturalHeight: number;
};

export type RenderTarget = {
  canvas: HTMLCanvasElement;
  /** 글자 층. 원문을 접근성 트리에 내보낸다(role="img"로 가리지 않는다). */
  textLayer: HTMLElement;
};

export type RenderOptions = { fitWidth: number; minScale?: number };

export interface PdfDocumentHandle {
  readonly numPages: number;
  /** 쪽을 `fitWidth`(CSS px) 너비에 맞춰 그린다. `minScale`보다 작아지면 그 배율로 그린다(상자 안에서 스크롤). 중단하면 조용히 거절한다. */
  renderPage(pageNumber: number, target: RenderTarget, options: RenderOptions, signal?: AbortSignal): Promise<RenderedPage>;
  destroy(): Promise<void>;
}

type PdfJs = typeof import("pdfjs-dist");
let library: Promise<PdfJs> | null = null;

function loadLibrary(): Promise<PdfJs> {
  library ??= import("pdfjs-dist").then((module) => {
    module.GlobalWorkerOptions.workerSrc = `${PDFJS_BASE}pdf.worker.min.mjs`;
    return module;
  });
  return library;
}

class Handle implements PdfDocumentHandle {
  constructor(
    private readonly pdfjs: PdfJs,
    private readonly document: PDFDocumentProxy,
  ) {}

  get numPages() {
    return this.document.numPages;
  }

  async renderPage(pageNumber: number, target: RenderTarget, options: RenderOptions, signal?: AbortSignal): Promise<RenderedPage> {
    const page = await this.document.getPage(pageNumber);
    const natural = page.getViewport({ scale: 1 });
    const scale = pageScale({ fitWidth: options.fitWidth, naturalWidth: natural.width, minScale: options.minScale });
    const viewport = page.getViewport({ scale });
    const ratio = window.devicePixelRatio || 1;
    const { canvas, textLayer } = target;
    canvas.width = Math.floor(viewport.width * ratio);
    canvas.height = Math.floor(viewport.height * ratio);
    canvas.style.width = `${viewport.width}px`;
    canvas.style.height = `${viewport.height}px`;
    textLayer.replaceChildren();
    textLayer.style.width = `${viewport.width}px`;
    textLayer.style.height = `${viewport.height}px`;
    textLayer.style.setProperty("--total-scale-factor", String(scale));

    let task: RenderTask | null = null;
    const cancel = () => task?.cancel();
    signal?.addEventListener("abort", cancel, { once: true });
    try {
      task = page.render({ canvas, viewport, transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0] });
      await task.promise;
      if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
      const layer = new this.pdfjs.TextLayer({ textContentSource: page.streamTextContent(), container: textLayer, viewport });
      await layer.render();
    } finally {
      signal?.removeEventListener("abort", cancel);
      page.cleanup();
    }
    return { width: viewport.width, height: viewport.height, scale, naturalWidth: natural.width, naturalHeight: natural.height };
  }

  async destroy() {
    // 로딩 작업을 파괴하면 문서와 워커 쪽 메모리, 진행 중인 Range 요청이 모두 정리된다.
    await this.document.loadingTask.destroy();
  }
}

/** 원문을 연다. 응답 오류(`ResponseException`, status)는 그대로 올린다: `isPdfRefusal`이 거절(404)과 그 밖을 가른다. */
export async function openPdf(url: string, signal?: AbortSignal): Promise<PdfDocumentHandle> {
  const pdfjs = await loadLibrary();
  const task: PDFDocumentLoadingTask = pdfjs.getDocument({
    url,
    // 같은 오리진 세션 쿠키로 인증한다. 필요한 구간만 Range로 받고 앞서 내려받지 않는다(조각마다 서버가 다시 판정한다).
    withCredentials: false,
    rangeChunkSize: 65536,
    disableStream: true,
    disableAutoFetch: true,
    cMapUrl: `${PDFJS_BASE}cmaps/`,
    cMapPacked: true,
    standardFontDataUrl: `${PDFJS_BASE}standard_fonts/`,
    wasmUrl: `${PDFJS_BASE}wasm/`,
    iccUrl: `${PDFJS_BASE}iccs/`,
  });
  const onAbort = () => void task.destroy();
  signal?.addEventListener("abort", onAbort, { once: true });
  try {
    const document = await task.promise;
    if (signal?.aborted) {
      await document.loadingTask.destroy();
      throw new DOMException("Aborted", "AbortError");
    }
    return new Handle(pdfjs, document);
  } finally {
    signal?.removeEventListener("abort", onAbort);
  }
}
