"use client";

import { useEffect, useRef, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "@/lib/utils";

export type MenuItem = { id: string; label: string; danger?: boolean; /** 이름 아래 보조 한 줄(새로 만들기의 편집 등급). */ description?: string; icon?: ReactNode };
export type MenuCloseReason = "select" | "escape" | "tab" | "outside";

type Props = {
  label: string;
  items: readonly MenuItem[];
  onSelect: (id: string) => void;
  onClose: (reason: MenuCloseReason) => void;
  className?: string;
  style?: CSSProperties;
  /** 메뉴를 연 단추. 이 단추를 누르는 것은 바깥 누름이 아니다(단추가 열고 닫는다). */
  trigger?: HTMLElement | null;
};

// 행 메뉴(WAI-ARIA menu 패턴): 열면 첫 항목에 포커스, ↑↓ 이동(끝에서 돌아옴), Home/End, Enter·Space 선택, Esc는 닫기, Tab도 닫기.
// 포커스를 어디로 돌릴지는 연 쪽이 정한다(onClose 사유로 구분). 메뉴는 연 컨트롤과 같은 층 안에 그려 서랍·대화상자의 포커스 가둠과 겹치지 않는다.
export function Menu({ label, items, onSelect, onClose, className, style, trigger }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  const triggerRef = useRef(trigger);
  triggerRef.current = trigger;

  useEffect(() => {
    root.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
    function onPointerDown(event: PointerEvent) {
      if (!(event.target instanceof Node) || root.current?.contains(event.target) || triggerRef.current?.contains(event.target)) return;
      close.current("outside");
    }
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, []);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const entries = Array.from(root.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? []);
    const index = entries.indexOf(document.activeElement as HTMLElement);
    const go = (target: number) => {
      event.preventDefault();
      entries[(target + entries.length) % entries.length]?.focus();
    };
    if (event.key === "ArrowDown") go(index + 1);
    else if (event.key === "ArrowUp") go(index - 1);
    else if (event.key === "Home") go(0);
    else if (event.key === "End") go(entries.length - 1);
    else if (event.key === "Escape") {
      // 위의 서랍·대화상자가 같은 Esc로 닫히지 않게 먼저 처리한 것으로 표시한다.
      event.preventDefault();
      close.current("escape");
    } else if (event.key === "Tab") close.current("tab");
  }

  return (
    <div
      ref={root}
      role="menu"
      aria-label={label}
      onKeyDown={onKeyDown}
      style={style}
      className={cn("z-30 flex min-w-48 flex-col rounded-md border border-border bg-surface p-1 shadow-raised", className)}
    >
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          role="menuitem"
          tabIndex={-1}
          onClick={() => {
            onSelect(item.id);
            close.current("select");
          }}
          className={cn(
            "flex min-h-touch-target w-full cursor-pointer items-center gap-space-sm rounded-sm border-0 bg-transparent px-space-md text-left text-body hover:bg-surface-muted focus-visible:bg-surface-muted",
            item.danger ? "text-danger-text" : "text-text",
          )}
        >
          {item.icon}
          <span className="flex min-w-0 flex-col">
            <span>{item.label}</span>
            {item.description ? <span className="text-caption text-text-muted">{item.description}</span> : null}
          </span>
        </button>
      ))}
    </div>
  );
}
