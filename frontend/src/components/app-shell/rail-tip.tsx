"use client";

import { useState, type ReactNode } from "react";

/**
 * 64px 레일 아이콘 버튼의 보이는 이름 툴팁(DR29). 이름은 버튼의 aria-label이 맡으므로 툴팁은 aria-hidden이고
 * role="tooltip"과 aria-describedby를 쓰지 않는다. hover와 키보드 초점(focus-visible)에 보이고 Esc로 닫힌다.
 */
export function RailTip({ label, children }: { label: string; children: ReactNode }) {
  const [dismissed, setDismissed] = useState(false);
  const reset = () => setDismissed(false);

  return (
    <span
      data-tipwrap=""
      data-dismissed={dismissed || undefined}
      className="group/tip relative inline-flex"
      onKeyDown={(event) => {
        if (event.key === "Escape") setDismissed(true);
      }}
      onMouseEnter={reset}
      onMouseLeave={reset}
      onFocus={reset}
    >
      {children}
      <span
        data-tip=""
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 left-[calc(100%+var(--spacing-space-sm))] z-50 hidden -translate-y-1/2 rounded-sm bg-text px-space-sm py-space-xs text-label whitespace-nowrap text-surface group-hover/tip:block group-has-[:focus-visible]/tip:block group-data-[dismissed]/tip:hidden group-data-[dismissed]/tip:group-hover/tip:hidden group-data-[dismissed]/tip:group-has-[:focus-visible]/tip:hidden"
      >
        {label}
      </span>
    </span>
  );
}
