"use client";

import { useRef, type ReactNode } from "react";
import { focusableWithin, useModalLayer } from "@/hooks/use-modal-layer";
import { cn } from "@/lib/utils";

export type OverlayProps = {
  open: boolean;
  onClose: () => void;
  /** left는 서랍(256px, shadow-drawer), right는 시트(400px, shadow-sheet). */
  side: "left" | "right";
  /** 대화상자 이름(서랍은 "메뉴"). 안의 제목으로 이름을 달 때는 labelledBy를 쓴다. */
  label?: string;
  /** 대화상자 이름이 될 안쪽 제목의 id(출처 패널 h2). */
  labelledBy?: string;
  children: ReactNode;
  /** 열린 동안 inert로 막을 뒤 내용(header, nav, main). */
  getInertTargets: () => Element[];
  /** 처음 포커스를 받을 곳. 기본은 층 안 첫 컨트롤. */
  getInitialFocus?: () => HTMLElement | null | undefined;
  className?: string;
  /** 패널 폭 등 덧붙일 클래스(트리 서랍은 w-tree-width). */
  panelClassName?: string;
};

// DS AppShell 카드의 kh-overlay + kh-scrim + kh-drawer/kh-sheet. 닫힌 층은 visibility를 250ms 뒤에 숨겨 퇴장 애니메이션을 보이되 Tab에는 걸리지 않게 inert를 건다.
// 진입 300ms, 퇴장 250ms, 둘 다 ease-out. 동작 줄이기면 전역 규칙이 즉시로 만든다.
export function Overlay({ open, onClose, side, label, labelledBy, children, getInertTargets, getInitialFocus, className, panelClassName }: OverlayProps) {
  const panel = useRef<HTMLDivElement>(null);
  useModalLayer({
    open,
    containerRef: panel,
    onClose,
    getInertTargets,
    getInitialFocus: () => getInitialFocus?.() ?? (panel.current ? focusableWithin(panel.current)[0] : null),
  });

  return (
    <div
      inert={!open}
      className={cn(
        "fixed inset-0 z-40 motion-safe:transition-[visibility] motion-safe:duration-0",
        open ? "visible motion-safe:delay-0" : "invisible motion-safe:delay-250",
        className,
      )}
    >
      <div
        data-testid="overlay-scrim"
        aria-hidden="true"
        data-open={open}
        onClick={onClose}
        className="absolute inset-0 bg-scrim opacity-0 data-[open=true]:opacity-100 motion-safe:transition-opacity motion-safe:duration-250 motion-safe:ease-ui-out motion-safe:data-[open=true]:duration-300"
      />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={labelledBy ? undefined : label}
        aria-labelledby={labelledBy}
        tabIndex={-1}
        data-open={open}
        className={cn(
          "absolute inset-y-0 flex flex-col overflow-y-auto bg-surface",
          "motion-safe:transition-transform motion-safe:duration-250 motion-safe:ease-ui-out motion-safe:data-[open=true]:duration-300",
          side === "left"
            ? "left-0 w-[min(var(--spacing-sidebar-width),85%)] -translate-x-full shadow-drawer data-[open=true]:translate-x-0"
            : "right-0 w-[min(var(--spacing-panel-width),100%)] translate-x-full shadow-sheet data-[open=true]:translate-x-0",
          panelClassName,
        )}
      >
        {children}
      </div>
    </div>
  );
}
