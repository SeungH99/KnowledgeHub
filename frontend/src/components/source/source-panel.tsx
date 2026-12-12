"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState, type Ref } from "react";
import { Button, buttonVariants } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api/client";
import type { CitationItem } from "@/lib/api/queries";
import { fetchChunk, isRefusal, type ChunkDetail } from "@/lib/api/viewer";
import { viewPath } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { sourceCopy } from "./copy";
import { EvidencePart } from "./evidence-parts";
import { OriginalViewer } from "./original-viewer";
import type { ResolvedSource } from "./source-model";

// 출처·원문 패널(KH-S06, DS SourcePanel). 순서 고정(DR3, DR33): ① 답변의 해당 문장 ② 문서명 · 버전 · 위치 한 줄 ③ 근거 부분(형식별) ④ [문서 화면에서 열기](아이콘 없음), PDF는 [원문 열기]도.
// 열 때마다 `GET chunks/`를 다시 부른다(DR8, 캐시 없음). 거절(404)이거나 인용한 버전과 달라졌으면 근거·이름·단추를 모두 가리고 한 줄만 보인다(DR9).

type Load = { status: "loading" } | { status: "ready"; chunk: ChunkDetail } | { status: "unavailable" } | { status: "error" };

/** 서버가 준 청크가 이 인용의 청크가 맞는가: 같은 청크·문서·버전이고 읽을 블록이 있다. 위치가 사라진 버전도 여기서 걸린다. */
function matches(chunk: ChunkDetail, citation: CitationItem): boolean {
  return chunk.chunk_id === citation.chunk_id && chunk.document.id === citation.document.id && chunk.version.id === citation.version.id && chunk.blocks.length > 0;
}

type BodyProps = {
  orgId: string;
  source: ResolvedSource;
  nonce: number;
  report: (available: boolean) => void;
  titleRef: React.RefObject<HTMLHeadingElement | null>;
};

function SourceBody({ orgId, source, nonce, report, titleRef }: BodyProps) {
  const { citation } = source;
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [retry, setRetry] = useState(0);
  const [mode, setMode] = useState<"evidence" | "original">("evidence");
  const [originalFailed, setOriginalFailed] = useState(false);
  const [checking, setChecking] = useState(false);
  // 근거 문단 페이드(200ms)는 이 출처를 처음 보일 때만이다. 같은 출처를 다시 열어 다시 조회하는 동안에는 하지 않는다.
  const [fade, setFade] = useState(true);
  const episode = useRef(0);
  const alive = useRef(true);
  const latest = useRef({ report });
  latest.current = { report };

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  function unavailable() {
    setLoad({ status: "unavailable" });
    setMode("evidence");
    setOriginalFailed(false);
    latest.current.report(false);
    titleRef.current?.focus();
  }

  useEffect(() => {
    const controller = new AbortController();
    if (episode.current > 0) setFade(false);
    episode.current += 1;
    setLoad({ status: "loading" });
    setMode("evidence");
    setOriginalFailed(false);
    fetchChunk(orgId, citation.chunk_id, controller.signal).then(
      (chunk) => {
        if (controller.signal.aborted) return;
        if (!matches(chunk, citation)) {
          setLoad({ status: "unavailable" });
          latest.current.report(false);
          return;
        }
        setLoad({ status: "ready", chunk });
        latest.current.report(true);
      },
      (error: unknown) => {
        if (controller.signal.aborted) return;
        if (isRefusal(error)) {
          setLoad({ status: "unavailable" });
          latest.current.report(false);
        } else setLoad({ status: "error" });
      },
    );
    return () => controller.abort();
    // citation 전체가 아니라 청크가 바뀔 때만 다시 묻는다. 같은 출처를 다시 열면 nonce가 바뀐다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, citation.chunk_id, nonce, retry]);

  /** [원문 열기]: 열기 직전 인용을 다시 확인하고 거절이면 가린다(화면정의서 KH-S06 행동). */
  async function openOriginal() {
    setChecking(true);
    setOriginalFailed(false);
    try {
      const chunk = await fetchChunk(orgId, citation.chunk_id);
      if (!alive.current) return;
      if (!matches(chunk, citation)) {
        unavailable();
        return;
      }
      setLoad({ status: "ready", chunk });
      setMode("original");
    } catch (error) {
      if (!alive.current) return;
      if (isRefusal(error) || (error instanceof ApiError && error.status === 401)) unavailable();
      else setOriginalFailed(true);
    } finally {
      if (alive.current) setChecking(false);
    }
  }

  if (load.status === "unavailable") {
    return (
      <div className="p-space-lg">
        <div role="status" className="flex items-start gap-space-md rounded-md bg-withheld-bg px-3.5 py-3 text-withheld-text">
          <Icon name="info" size="lg" className="mt-0.5" />
          <strong className="font-medium">{sourceCopy.unavailable}</strong>
        </div>
      </div>
    );
  }

  const title = load.status === "ready" ? load.chunk.document.title : citation.document.title;
  const versionNo = load.status === "ready" ? load.chunk.version.version_no : citation.version.version_no;
  const label = load.status === "ready" ? load.chunk.location_label : citation.location_label;
  const isPdf = load.status === "ready" && load.chunk.document.format === "pdf";

  return (
    <div className="flex flex-col gap-space-base p-space-lg" aria-busy={load.status === "loading" || undefined}>
      {mode === "original" && load.status === "ready" ? (
        <OriginalViewer
          chunk={load.chunk}
          onBack={() => setMode("evidence")}
          onRefused={unavailable}
          onFailed={() => {
            setMode("evidence");
            setOriginalFailed(true);
          }}
        />
      ) : (
        <>
          {source.sentence ? <p className="m-0 text-body text-text-secondary">{sourceCopy.sentence(source.sentence)}</p> : null}
          <div className="flex flex-wrap items-baseline gap-space-sm">
            <strong className={cn("font-medium", load.status === "loading" ? "text-text-muted" : "text-text")}>{title}</strong>
            <span className="text-caption text-text-muted tabular-nums">{sourceCopy.meta(versionNo, label)}</span>
            {load.status === "loading" ? <span className="text-caption text-text-secondary">{sourceCopy.loadingNote}</span> : null}
          </div>

          {load.status === "loading" ? (
            <div aria-hidden="true" className="flex flex-col gap-space-sm">
              <Skeleton className="w-[96%]" />
              <Skeleton className="w-[90%]" />
              <Skeleton className="w-[94%]" />
              <Skeleton className="w-[64%]" />
            </div>
          ) : null}

          {load.status === "error" ? (
            <div role="alert" className="flex flex-wrap items-start gap-space-md rounded-md bg-danger-bg px-3.5 py-3 text-danger-text">
              <Icon name="triangle-alert" size="lg" className="mt-0.5" />
              <div className="flex min-w-[10rem] flex-1 flex-col gap-0.5">
                <strong className="font-medium">{sourceCopy.chunkFailed.title}</strong>
                <span>{sourceCopy.chunkFailed.body}</span>
              </div>
              <Button variant="secondary" onClick={() => setRetry((value) => value + 1)}>
                <Icon name="rotate-cw" />
                {sourceCopy.chunkFailed.retry}
              </Button>
            </div>
          ) : null}

          {load.status === "ready" ? (
            <>
              <div data-evidence className={cn(fade && "motion-safe:animate-evidence-in")}>
                <EvidencePart blocks={load.chunk.blocks} kind={String(load.chunk.locator.kind)} />
              </div>

              {originalFailed ? (
                <div role="alert" className="flex flex-wrap items-start gap-space-md rounded-md bg-danger-bg px-3.5 py-3 text-danger-text">
                  <Icon name="triangle-alert" size="lg" className="mt-0.5" />
                  <div className="flex min-w-[10rem] flex-1 flex-col gap-0.5">
                    <strong className="font-medium">{sourceCopy.originalFailed.title}</strong>
                    <span>{sourceCopy.originalFailed.body}</span>
                  </div>
                  <Button variant="secondary" busy={checking} onClick={() => void openOriginal()}>
                    <Icon name="rotate-cw" />
                    {sourceCopy.originalFailed.retry}
                  </Button>
                </div>
              ) : null}

              <div className="flex flex-wrap gap-space-sm">
                <Link
                  href={viewPath(orgId, load.chunk.document.id, { versionId: citation.version.id, locators: load.chunk.blocks.map((block) => block.locator) })}
                  className={buttonVariants({ variant: "secondary" })}
                >
                  {sourceCopy.openDocument}
                </Link>
                {isPdf && !originalFailed ? (
                  <Button variant="secondary" busy={checking} onClick={() => void openOriginal()}>
                    <Icon name="file-text" />
                    {sourceCopy.openOriginal}
                  </Button>
                ) : null}
              </div>
            </>
          ) : null}
        </>
      )}
    </div>
  );
}

export type SourcePanelProps = {
  orgId: string;
  source: ResolvedSource;
  /** 같은 출처를 다시 열 때마다 바뀐다. 다시 조회한다. */
  nonce: number;
  onGo: (citation: CitationItem) => void;
  onClose: () => void;
  /** 이 출처의 근거를 지금 확인할 수 있는가(답의 번호 표식과 출처 목록 항목이 "확인 불가"로 바뀐다). */
  onAvailability: (available: boolean) => void;
  /** 제목(h2): 열면 포커스를 받는다(호스트가 옮긴다). */
  titleRef?: Ref<HTMLHeadingElement>;
  titleId?: string;
};

export function SourcePanel({ orgId, source, nonce, onGo, onClose, onAvailability, titleRef, titleId }: SourcePanelProps) {
  const ownTitle = useRef<HTMLHeadingElement>(null);
  const generated = useId();
  const id = titleId ?? generated;
  const index = source.ordered.findIndex((item) => item.id === source.citation.id);
  const { previous, next } = source;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 items-center justify-between gap-space-sm border-b border-border py-2.5 pr-3 pl-5">
        <h2
          id={id}
          ref={(node) => {
            ownTitle.current = node;
            if (typeof titleRef === "function") titleRef(node);
            else if (titleRef) titleRef.current = node;
          }}
          tabIndex={-1}
          className="m-0 font-head text-title text-text outline-none"
        >
          {sourceCopy.title} <span className="tabular-nums">{sourceCopy.position(index + 1, source.total)}</span>
        </h2>
        <div className="flex gap-1">
          <Button variant="ghost" size="icon" aria-label={sourceCopy.previous} aria-disabled={previous ? undefined : true} onClick={() => previous && onGo(previous)}>
            <Icon name="chevron-left" />
          </Button>
          <Button variant="ghost" size="icon" aria-label={sourceCopy.next} aria-disabled={next ? undefined : true} onClick={() => next && onGo(next)}>
            <Icon name="chevron-right" />
          </Button>
          <Button variant="ghost" size="icon" aria-label={sourceCopy.close} onClick={onClose}>
            <Icon name="x" />
          </Button>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <SourceBody key={`${source.turnId}.${source.citation.id}`} orgId={orgId} source={source} nonce={nonce} report={onAvailability} titleRef={ownTitle} />
      </div>
    </div>
  );
}
