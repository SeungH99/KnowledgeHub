"use client";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { InlineAlert } from "@/components/ui/inline-alert";
import { editorCopy } from "./copy";
import type { Conflict } from "./use-editor-session";

/**
 * 저장 충돌(DR37, 세부 확정 22): alertdialog, 긴 단추 두 개는 세로로 쌓고 위험 버튼은 없다. Esc는 [내 내용 계속 보기].
 * 앞의 단추는 한 번에 내 내용을 충돌 사본으로 남기고 최신 버전 기준의 새 임시 저장을 연다. 이전 충돌 사본이 있으면 한 줄과 [이전 사본 보기]를 더하고,
 * 이 단추를 누른 뒤에만 이전 사본을 덮는다.
 */
export function ConflictDialog({ conflict, onConvert, onKeep, onViewPrevious }: { conflict: Conflict | null; onConvert: () => void; onKeep: () => void; onViewPrevious: () => void }) {
  const copy = editorCopy.conflict;
  return (
    <Dialog open={conflict !== null} onClose={onKeep} title={copy.title}>
      <div className="flex flex-col gap-space-md">
        <p className="m-0">{copy.body}</p>
        {conflict?.existing ? (
          <div className="flex flex-col items-start gap-space-xs">
            <p className="m-0">{copy.previous}</p>
            <Button variant="ghost" className="px-space-sm" onClick={onViewPrevious}>
              {copy.viewPrevious}
            </Button>
          </div>
        ) : null}
        {conflict?.failure ? (
          <InlineAlert variant="danger" title={conflict.failure[0]}>
            {conflict.failure[1]}
          </InlineAlert>
        ) : null}
        <div className="flex flex-col gap-space-sm">
          <Button variant="secondary" onClick={onKeep} disabled={conflict?.busy}>
            {copy.keepViewing}
          </Button>
          <Button busy={conflict?.busy} onClick={onConvert}>
            {copy.copyAndOpen}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
