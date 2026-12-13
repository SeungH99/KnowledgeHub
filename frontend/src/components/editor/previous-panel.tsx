"use client";

import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { InlineAlert } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import { openSource } from "./source-text";
import { editorCopy, monthDayClock } from "./copy";
import type { PreviousPanel } from "./use-editor-session";

/** "내 이전 내용"(충돌 사본, 세부 확정 21): 오른쪽 400px 읽기 전용 패널과 머리 [닫기]. 열면 제목에 포커스. 사본은 만든 사람만 읽고 30일 보관한다. */
export function PreviousPanelView({ panel, onClose }: { panel: PreviousPanel; onClose: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <aside aria-label={editorCopy.previousPanel.title} className="flex w-full shrink-0 flex-col gap-space-sm border-l border-border bg-surface p-space-base xl:w-panel-width">
      <div className="flex items-start justify-between gap-space-md">
        <h2 ref={heading} tabIndex={-1} className="m-0 font-head text-title text-text outline-none">
          {editorCopy.previousPanel.title}
        </h2>
        <Button variant="secondary" onClick={onClose}>
          {editorCopy.previousPanel.close}
        </Button>
      </div>
      {panel.status === "loading" ? (
        <div role="status" aria-label={editorCopy.previousPanel.loading} className="flex flex-col gap-space-sm">
          <Skeleton className="w-1/2" />
          <Skeleton className="w-full" />
          <Skeleton className="w-2/3" />
        </div>
      ) : null}
      {panel.status === "failed" ? <InlineAlert variant="danger" title={editorCopy.previousPanel.loadFailed} /> : null}
      {panel.status === "ready" ? (
        <>
          <p className="m-0 text-caption text-text-secondary">{editorCopy.previousPanel.description(monthDayClock(new Date(panel.draft.updated_at)))}</p>
          <pre
            tabIndex={0}
            aria-label={`${editorCopy.previousPanel.title} 본문`}
            className="m-0 min-h-0 flex-1 overflow-auto rounded-lg border border-border-control bg-surface p-space-md font-mono text-[13px] leading-[1.7] whitespace-pre-wrap text-text"
          >
            {openSource(panel.draft.content).text}
          </pre>
        </>
      ) : null}
    </aside>
  );
}
