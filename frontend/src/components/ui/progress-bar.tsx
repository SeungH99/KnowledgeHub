import { useId } from "react";

/** 결정형 진행 막대(DS ProgressBar, DR12). 채움은 slate(파랑은 행동과 출처 전용), 끝은 각지고, 폭 전환 150ms는 동작 줄이기면 즉시다. */
export function ProgressBar({ label, value }: { label: string; value: number }) {
  const labelId = useId();
  const percent = Math.min(100, Math.max(0, Math.round(value)));
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-space-sm">
        <span id={labelId} className="text-body text-text">
          {label}
        </span>
        <span aria-hidden="true" className="text-caption text-text-muted tabular-nums">
          {percent}%
        </span>
      </div>
      <div
        role="progressbar"
        aria-labelledby={labelId}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-valuetext={`${percent}%, ${label}`}
        className="h-2 overflow-hidden bg-surface-muted"
      >
        <div className="h-full bg-slate motion-safe:transition-[width] motion-safe:duration-150 motion-safe:ease-ui-out" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}
