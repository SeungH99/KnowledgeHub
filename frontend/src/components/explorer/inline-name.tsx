"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Icon } from "@/components/ui/icon";
import { cn } from "@/lib/utils";
import type { FieldResult } from "./use-explorer";

type Props = {
  label: string;
  initial: string;
  /** 처음 선택해 둘 앞부분 글자 수(새 문서는 확장자 앞부분, DR38). 없으면 전체. */
  selectLength?: number;
  /** Enter로 확정할 때 부른다. 오류 문구를 돌려주면 칸 아래에 보이고 입력은 그대로 남는다. */
  onSubmit: (value: string) => Promise<FieldResult>;
  onCancel: () => void;
  onChange?: (value: string) => void;
  leading?: ReactNode;
  className?: string;
};

// 윈도우식 인라인 이름 칸(DR38). 보이는 라벨이 없어 aria-label이 이름이다. Enter 확정, Esc 취소, 오류는 칸 아래 danger-text(role=alert).
export function InlineName({ label, initial, selectLength, onSubmit, onCancel, onChange, leading, className }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const errorId = useId();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    const element = input.current;
    element?.focus();
    element?.setSelectionRange(0, selectLength ?? element.value.length);
    return () => {
      alive.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className={cn("flex min-w-0 flex-1 flex-col gap-1", className)}>
      <div className="flex min-w-0 items-center gap-space-sm">
        {leading}
        <input
          ref={input}
          aria-label={label}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          defaultValue={initial}
          readOnly={busy}
          autoComplete="off"
          spellCheck={false}
          onChange={(event) => {
            setError(null);
            onChange?.(event.target.value);
          }}
          onKeyDown={async (event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
              // 보내는 중에는 닫지 않는다. 닫으면 늦게 온 답이 닫힌 칸에 반영되고 포커스를 가져간다.
              if (!busy) onCancel();
            } else if (event.key === "Enter" && !event.nativeEvent.isComposing) {
              event.preventDefault();
              event.stopPropagation();
              if (busy) return;
              setBusy(true);
              const message = await onSubmit(event.currentTarget.value);
              if (!alive.current) return;
              setBusy(false);
              setError(message);
              if (message) input.current?.focus();
            }
          }}
          className={cn(
            "h-8 min-w-0 flex-1 rounded-md border border-border-control bg-surface px-space-sm text-body text-text aria-invalid:border-danger-text",
            busy && "opacity-60",
          )}
        />
      </div>
      {error ? (
        <p id={errorId} role="alert" className="m-0 flex items-start gap-1.5 text-caption text-danger-text">
          <Icon name="triangle-alert" className="mt-0.5" />
          <span className="flex flex-col">
            {error.split("\n").map((line) => (
              <span key={line}>{line}</span>
            ))}
          </span>
        </p>
      ) : null}
    </div>
  );
}
