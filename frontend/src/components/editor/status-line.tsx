"use client";

import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import type { AutosaveState } from "./autosave";
import { clock, editorCopy } from "./copy";

/**
 * 상태 줄 4상태(DR39, DR37): 임시 저장됨 · 시각 / 임시 저장 중 / 임시 저장 실패 + [다시 시도] / 편집 잠금이 풀렸습니다.
 * 앞 셋은 polite(role=status), 잠금을 잃음은 alert(별도 요소라 나타날 때 바로 읽힌다). 실패에는 화면 읽기 프로그램용으로 입력이 남아 있다는 보충이 붙는다.
 */
export function StatusLine({ state, lost, onRetry }: { state: AutosaveState; lost: boolean; onRetry: () => void }) {
  if (lost) {
    return (
      <div role="alert" aria-label={editorCopy.status.label} className="inline-flex items-center gap-space-sm text-body font-medium text-text">
        <Icon name="triangle-alert" />
        {editorCopy.status.lost}
      </div>
    );
  }
  return (
    <div role="status" aria-label={editorCopy.status.label} className="inline-flex flex-wrap items-center gap-space-sm text-body text-text-secondary">
      {state.kind === "saved" ? (
        <>
          <Icon name="circle-check" className="text-success" />
          <span className="tabular-nums">{editorCopy.status.saved(clock(state.at))}</span>
        </>
      ) : null}
      {state.kind === "saving" ? (
        <>
          <Icon name="loader-circle" spin />
          {editorCopy.status.saving}
        </>
      ) : null}
      {state.kind === "failed" ? (
        <>
          <span className="inline-flex items-center gap-space-sm font-medium text-danger-text">
            <Icon name="circle-x" />
            {editorCopy.status.failed}
          </span>
          <span className="sr-only">{editorCopy.status.failedNote}</span>
          <Button variant="secondary" onClick={onRetry}>
            <Icon name="rotate-cw" />
            {editorCopy.status.retry}
          </Button>
        </>
      ) : null}
    </div>
  );
}
