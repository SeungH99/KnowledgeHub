"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import type { DocumentView } from "@/lib/api/viewer";
import { fetchViewContent, isRefusal } from "@/lib/api/viewer";
import { anchorOf, type Locator } from "@/lib/locator";
import { viewerCopy } from "@/components/source/copy";
import { frameDocument, markCited } from "./cited-frame";

type Props = {
  orgId: string;
  view: DocumentView;
  /** 강조할 위치. 비어 있으면 강조 없이 열린다(옛 버전 인용, D67). */
  locators: readonly Locator[];
  /** 거절(404): 화면이 같은 "접근할 수 없는 문서" 상태로 바뀐다. */
  onRefused: () => void;
  /** 위치로 이동을 마쳤다(포커스를 뷰어 제목에 둔다). */
  onPositioned: () => void;
};

/**
 * html 뷰어(Word·HTML·마크다운·텍스트의 정화 HTML, 시스템 아키텍처 3.5절): `<iframe sandbox="allow-same-origin" srcdoc>`, 스크립트 없음.
 * 같은 출처라 부모가 `contentDocument`로 인용 위치(`data-loc`)에 표시를 달고 스크롤한다. iframe은 내용 높이만큼 늘려 부모의 한 스크롤만 쓴다.
 * 샌드박스에 `allow-popups`를 주지 않아 문서 안 링크는 열리지 않는다(API 명세서가 정한 속성 그대로).
 */
export function HtmlViewer({ view, locators, onRefused, onPositioned }: Props) {
  const iframe = useRef<HTMLIFrameElement>(null);
  const [state, setState] = useState<{ status: "loading" } | { status: "ready"; html: string } | { status: "error" }>({ status: "loading" });
  const [retry, setRetry] = useState(0);
  const latest = useRef({ onRefused, onPositioned });
  latest.current = { onRefused, onPositioned };

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    fetchViewContent(view.content_url, controller.signal).then(
      (stored) => !controller.signal.aborted && setState({ status: "ready", html: frameDocument(stored) }),
      (error: unknown) => {
        if (controller.signal.aborted) return;
        if (isRefusal(error)) latest.current.onRefused();
        else setState({ status: "error" });
      },
    );
    return () => controller.abort();
  }, [view.content_url, retry]);

  const wanted = useMemo(() => locators.map((locator) => anchorOf(locator)).join("|"), [locators]);

  const fit = useCallback(() => {
    const node = iframe.current;
    const doc = node?.contentDocument;
    if (node && doc) node.style.height = `${Math.max(doc.documentElement.scrollHeight, 240)}px`;
  }, []);

  useEffect(() => {
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [fit]);

  const onLoad = useCallback(() => {
    const doc = iframe.current?.contentDocument;
    if (!doc) return;
    fit();
    markCited(doc, locators)?.scrollIntoView({ block: "center" });
    latest.current.onPositioned();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fit, wanted]);

  if (state.status === "loading") {
    return (
      <div aria-busy="true" aria-label={viewerCopy.loading} className="flex flex-col gap-space-md rounded-md border border-border p-space-lg">
        <Skeleton className="w-1/3" />
        <Skeleton className="w-full" />
        <Skeleton className="w-5/6" />
        <Skeleton className="w-full" />
        <Skeleton className="w-2/3" />
      </div>
    );
  }
  if (state.status === "error") {
    return (
      <div className="flex flex-col items-start gap-space-md">
        <InlineAlert variant="danger" title={viewerCopy.failed.title}>
          {viewerCopy.failed.body}
        </InlineAlert>
        <Button variant="secondary" onClick={() => setRetry((value) => value + 1)}>
          <Icon name="rotate-cw" />
          {viewerCopy.failed.retry}
        </Button>
      </div>
    );
  }
  return (
    <iframe
      ref={iframe}
      title={view.document.title}
      sandbox="allow-same-origin"
      srcDoc={state.html}
      onLoad={onLoad}
      className="block min-h-60 w-full rounded-md border border-border bg-white"
    />
  );
}
