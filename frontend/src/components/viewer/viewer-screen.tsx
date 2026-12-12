"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { useOrg } from "@/components/app-shell/org-shell";
import { viewerCopy } from "@/components/source/copy";
import { Button } from "@/components/ui/button";
import { FORMAT_ICON_NAMES, FormatIcon, Icon, type FormatIconKey } from "@/components/ui/icon";
import { InlineAlert, StatePanel } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import { fetchDocumentView, isRefusal, type DocumentView } from "@/lib/api/viewer";
import { locatorLabel, locatorsFromParams, type Locator } from "@/lib/locator";
import { documentsPath } from "@/lib/routes";
import { HtmlViewer } from "./html-viewer";
import { PdfViewer } from "./pdf-viewer";

// KH-S10 열람 전용 문서 화면(화면정의서 KH-S10, 확장 D57·D67). 모든 역할이 쓰고(ADMIN의 관리 화면 KH-S05는 따로) 읽기 전용이라 편집·올리기·이름 바꾸기·지우기 단추가 없다.
// 판정은 요청마다 서버가 한다(`no-store, private`). 화면은 응답을 상태에만 두고 열 때마다 다시 묻는다. 거절은 이유와 상관없이 같은 문구다.

type Load = { status: "loading" } | { status: "ready"; view: DocumentView } | { status: "unavailable" } | { status: "error" };

export type ViewerProps = {
  orgId: string;
  view: DocumentView;
  /** 강조할 위치. 인용이 없거나 옛 버전이면 비어 있다. */
  locators: readonly Locator[];
  onRefused: () => void;
  onPositioned: () => void;
};

/** 뷰어 종류 -> 화면. 새 형식의 뷰어(표 행 창 등)는 여기 한 줄을 더한다. 모르는 종류는 아래 UnsupportedViewer다. */
const VIEWERS: Record<string, ComponentType<ViewerProps>> = { pdfjs: PdfViewer, html: HtmlViewer };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const iconKey = (format: string): FormatIconKey => ((FORMAT_ICON_NAMES as string[]).includes(format) ? (format as FormatIconKey) : "txt");

function UnsupportedViewer({ onPositioned }: ViewerProps) {
  useEffect(() => onPositioned(), [onPositioned]);
  return (
    <InlineAlert variant="info" title={viewerCopy.unsupported.title}>
      {viewerCopy.unsupported.body}
    </InlineAlert>
  );
}

export function ViewerScreen({ documentId }: { documentId: string }) {
  const { org } = useOrg();
  const params = useSearchParams();
  const searchText = params?.toString() ?? "";
  const cited = useMemo(() => {
    const query = new URLSearchParams(searchText);
    const raw = query.get("version_id");
    return { versionId: raw && UUID.test(raw) ? raw : null, locators: locatorsFromParams(query) };
  }, [searchText]);
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [reload, setReload] = useState(0);
  const title = useRef<HTMLHeadingElement>(null);
  const focusTitle = useCallback(() => title.current?.focus(), []);

  useEffect(() => {
    const controller = new AbortController();
    setLoad({ status: "loading" });
    fetchDocumentView(org.id, documentId, cited.versionId, controller.signal).then(
      (view) => !controller.signal.aborted && setLoad({ status: "ready", view }),
      (error: unknown) => {
        if (controller.signal.aborted) return;
        setLoad(isRefusal(error) ? { status: "unavailable" } : { status: "error" });
      },
    );
    return () => controller.abort();
  }, [org.id, documentId, cited.versionId, reload]);

  if (load.status === "loading") {
    return (
      <div role="status" aria-label={viewerCopy.loading} className="mx-auto flex w-full max-w-4xl flex-col gap-space-md p-space-base md:p-space-lg">
        <Skeleton className="h-6 w-1/3" />
        <Skeleton className="h-4 w-1/4" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (load.status === "unavailable") {
    return (
      <div className="p-space-base md:p-space-lg">
        <StatePanel
          title={viewerCopy.inaccessible.title}
          action={
            <Link href={documentsPath(org.id)} className="inline-flex min-h-touch-target items-center text-primary underline underline-offset-2">
              {viewerCopy.backToDocuments}
            </Link>
          }
        >
          {viewerCopy.inaccessible.body}
        </StatePanel>
      </div>
    );
  }
  if (load.status === "error") {
    return (
      <div className="flex max-w-answer-max flex-col items-start gap-space-md p-space-base md:p-space-lg">
        <InlineAlert variant="danger" title={viewerCopy.failed.title}>
          {viewerCopy.failed.body}
        </InlineAlert>
        <Button variant="secondary" onClick={() => setReload((value) => value + 1)}>
          <Icon name="rotate-cw" />
          {viewerCopy.failed.retry}
        </Button>
      </div>
    );
  }

  const { view } = load;
  // 인용한 버전이 지금 활성이 아니면 서버가 현재 버전을 열고 notice를 준다. 위치는 옛 버전의 것이라 강조하지 않는다(D67).
  // 위치는 인용한 버전을 서버에 보냈고(`version_id`) 그 버전이 지금도 활성일 때만 쓴다. 버전을 모르면 그 위치가 이 버전의 것인지 알 수 없어 강조하지 않는다.
  const locators = view.notice || !cited.versionId ? [] : cited.locators;
  const location = locatorLabel(locators[0]);
  const Viewer = VIEWERS[view.viewer] ?? UnsupportedViewer;

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-space-md p-space-base md:p-space-lg">
      <header className="flex flex-col gap-0.5">
        <h1 ref={title} tabIndex={-1} className="m-0 flex items-center gap-space-sm font-head text-heading text-text outline-none">
          <FormatIcon format={iconKey(view.document.format)} />
          {view.document.title}
        </h1>
        <p className="m-0 text-caption text-text-muted tabular-nums">{viewerCopy.meta(view.version.version_no, location)}</p>
      </header>

      {view.notice ? (
        <div role="status" className="flex items-start gap-space-md rounded-md bg-info-bg px-3.5 py-3 text-info-text">
          <Icon name="info" size="lg" className="mt-0.5" />
          <span>{view.notice.message}</span>
        </div>
      ) : null}

      <Viewer
        orgId={org.id}
        view={view}
        locators={locators}
        onRefused={() => setLoad({ status: "unavailable" })}
        onPositioned={focusTitle}
      />
    </div>
  );
}
