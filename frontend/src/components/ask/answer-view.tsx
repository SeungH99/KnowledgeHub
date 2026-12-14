"use client";

import { Fragment, useId, useState } from "react";
import type { CitationItem, QueryResult } from "@/lib/api/queries";
import { CitationMarker } from "@/components/ui/citation-marker";
import { Icon } from "@/components/ui/icon";
import { useSourceStatus } from "@/components/source/source-status";
import { citationNumbers } from "./ask-model";
import { askCopy } from "./copy";

/** 번호 표식이나 출처 목록 항목을 눌렀다. 출처·원문 패널(KH-S06)은 이 한 곳에 붙는다(이슈 15에서는 아무 일도 하지 않는다). */
export type CitationTarget = {
  citation: CitationItem;
  number: number;
  /** 이 인용이 든 턴의 서버 ID(패널 주소 `source={turnId}.{citationId}`). 서버가 턴을 알리기 전이면 null. */
  turnId: string | null;
  trigger: HTMLElement | null;
};
export type OpenCitation = (target: CitationTarget) => void;

const PREVIEW_CHARS = 90;

function formatDecidedAt(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

/** 표식 위에 마우스를 올리거나 키보드로 초점이 가면 뜨는 미리보기(DR2). 터치에서는 마우스 포인터가 아니라 뜨지 않고 바로 패널로 간다. 층 50. Esc로 닫힌다. */
function MarkerWithPreview({ citation, number, active, unavailable, onOpen }: { citation: CitationItem; number: number; active: boolean; unavailable: boolean; onOpen: (trigger: HTMLElement) => void }) {
  const [shown, setShown] = useState(false);
  const label = `${citation.document.title} ${citation.location_label}`;
  const passage = citation.paragraphs[0]?.text ?? "";
  return (
    <span
      className="relative inline-block [&+&]:ml-space-md"
      onPointerEnter={(event) => setShown(event.pointerType === "mouse")}
      onPointerLeave={() => setShown(false)}
      onFocus={() => setShown(true)}
      onBlur={() => setShown(false)}
      onKeyDown={(event) => {
        if (event.key === "Escape") setShown(false);
      }}
    >
      <CitationMarker number={number} label={unavailable ? undefined : label} active={active} unavailable={unavailable} onOpen={onOpen} />
      {shown && !unavailable ? (
        <span data-testid="citation-preview" className="pointer-events-none absolute top-full left-0 z-50 mt-1 flex w-64 flex-col gap-0.5 rounded-md border border-border bg-surface p-space-md text-left text-caption font-normal text-text shadow-raised">
          <span className="font-medium">{citation.document.title}</span>
          <span className="text-text-muted">{askCopy.sourceMeta(citation.version.version_no, citation.location_label)}</span>
          {passage ? <span className="text-text-secondary">{passage.length > PREVIEW_CHARS ? `${passage.slice(0, PREVIEW_CHARS)}…` : passage}</span> : null}
        </span>
      ) : null}
    </span>
  );
}

/** 답변 하나(answered). 말풍선 없이 본문 폭의 글이고 블록 끝에 번호 표식(DR19, DR2), 아래에 검증 표기와 출처 목록. */
export function AnswerView({ result, live = false, turnId = null, onOpenCitation }: { result: QueryResult; live?: boolean; turnId?: string | null; onOpenCitation: OpenCitation }) {
  const status = useSourceStatus();
  const numbers = citationNumbers(result);
  const byId = new Map(result.citations.map((citation) => [citation.id, citation]));
  const sources = result.citations.slice().sort((a, b) => numbers[a.id] - numbers[b.id]);
  const [open, setOpen] = useState(false);
  const foldId = useId();
  const hasFold = live && Boolean(result.retrieval_path || result.decided_at);
  // 확인 불가 출처가 하나라도 있으면 "모든 문장을 원문 인용으로 확인했습니다"를 보이지 않는다(DR28).
  const anyUnavailable = result.citations.some((citation) => status.isUnavailable(turnId, citation.id));

  return (
    <div className="flex flex-col gap-space-base">
      {/* 모델은 문장을 인용 경계에서 끊어 보낸다. 블록마다 문단을 만들면 한 문장이 여러 줄로 갈라지므로 한 흐름에 이어 붙이고(연결 블록 " ", "하고,"도 그대로),
          문단 나눔은 모델이 쓴 "\n\n"(whitespace-pre-wrap)에서만 생긴다. 번호 표식은 블록 글 바로 뒤(DR19). */}
      <p className="m-0 whitespace-pre-wrap text-answer text-text">
        {(result.answer?.blocks ?? []).map((block, index) => (
          <Fragment key={index}>
            <span>{block.text}</span>
            {block.citation_ids.map((id, position) => {
              const citation = byId.get(id);
              if (!citation) return null;
              return (
                <span key={`${id}-${position}`}>
                  {" "}
                  <MarkerWithPreview
                    citation={citation}
                    number={numbers[id]}
                    active={status.isActive(turnId, id)}
                    unavailable={status.isUnavailable(turnId, id)}
                    onOpen={(trigger) => onOpenCitation({ citation, number: numbers[id], turnId, trigger })}
                  />
                </span>
              );
            })}
          </Fragment>
        ))}
      </p>

      {anyUnavailable ? null : (
        <p className="m-0 flex items-center gap-space-sm text-caption text-success">
          <Icon name="check" />
          {askCopy.verified}
        </p>
      )}

      {hasFold ? (
        <div className="flex flex-col items-start">
          <button
            type="button"
            aria-expanded={open}
            aria-controls={open ? foldId : undefined}
            onClick={() => setOpen((value) => !value)}
            className="inline-flex min-h-touch-target cursor-pointer items-center gap-space-xs rounded-md bg-transparent px-1 text-caption text-text-secondary hover:text-text"
          >
            {askCopy.aboutAnswer}
            <Icon name="chevron-down" className={open ? "rotate-180" : undefined} />
          </button>
          {open ? (
            <div id={foldId} className="flex flex-col gap-0.5 pb-1 text-caption text-text-muted">
              {result.retrieval_path ? <span>{askCopy.retrievalPath(result.retrieval_path)}</span> : null}
              {result.decided_at ? <span>{askCopy.decidedAt(formatDecidedAt(result.decided_at))}</span> : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {sources.length > 0 ? (
        <section aria-label={askCopy.sourcesLabel(sources.length)} className="flex flex-col border-t border-border pt-2.5">
          <h3 className="m-0 pb-1 text-label text-text-muted">{askCopy.sourcesLabel(sources.length)}</h3>
          {sources.map((citation) => {
            const number = numbers[citation.id];
            const unavailable = status.isUnavailable(turnId, citation.id);
            return (
              <button
                key={citation.id}
                type="button"
                aria-label={unavailable ? askCopy.sourceUnavailable(number) : askCopy.sourceName(number, citation.document.title, askCopy.sourceMeta(citation.version.version_no, citation.location_label))}
                aria-current={status.isActive(turnId, citation.id) || undefined}
                onClick={(event) => onOpenCitation({ citation, number, turnId, trigger: event.currentTarget })}
                className="flex min-h-touch-target w-full cursor-pointer items-center gap-2.5 rounded-md bg-transparent px-1 text-left text-body text-text hover:bg-surface-muted"
              >
                <span aria-hidden="true" className="flex size-5 shrink-0 items-center justify-center rounded-sm bg-slate font-head text-marker text-on-slate">
                  {number}
                </span>
                {unavailable ? (
                  <span className="min-w-0 flex-1 text-text-muted">{askCopy.unavailableShort}</span>
                ) : (
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{citation.document.title}</span>
                    <span className="block text-caption text-text-muted">{askCopy.sourceMeta(citation.version.version_no, citation.location_label)}</span>
                  </span>
                )}
              </button>
            );
          })}
        </section>
      ) : null}
    </div>
  );
}

/** evidence_only의 발췌 목록: 문서 · 버전 · 위치와 근거 부분. 답처럼 읽히는 문장은 없다. 허용된 근거만 서버가 준다. */
export function EvidenceExcerpts({ items }: { items: readonly CitationItem[] }) {
  if (items.length === 0) return null;
  return (
    <ul aria-label={askCopy.excerptLabel} className="m-0 flex list-none flex-col gap-space-sm p-0">
      {items.map((item) => (
        <li key={item.id} className="flex flex-col gap-1.5 rounded-md border border-border bg-surface px-3.5 py-3">
          <span className="text-caption text-text-muted">
            {item.document.title} · {askCopy.sourceMeta(item.version.version_no, item.location_label)}
          </span>
          <span className="whitespace-pre-wrap text-body text-text">{item.paragraphs.map((paragraph) => paragraph.text).join("\n")}</span>
        </li>
      ))}
    </ul>
  );
}
