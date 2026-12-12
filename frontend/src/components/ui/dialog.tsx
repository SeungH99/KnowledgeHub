"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useModalLayer } from "@/hooks/use-modal-layer";
import { prefersReducedMotion } from "@/lib/motion";
import { cn } from "@/lib/utils";

const EXIT_MS = 250;

export type DialogProps = {
  open: boolean;
  /** [취소]와 Esc가 부른다. 막(scrim)을 눌러도 닫히지 않는다(DR26). */
  onClose: () => void;
  title: string;
  children?: ReactNode;
  /** 버튼 줄. 오른쪽 끝에 확정, 그 왼쪽에 [취소]. */
  actions?: ReactNode;
  /** 선택 칸이나 입력이 없는 확인은 alertdialog, 있으면 dialog(세션 만료, 범위 선택). */
  role?: "alertdialog" | "dialog";
  /** false면 Esc로 닫히지 않는다(세션 만료 대화상자). */
  closeOnEscape?: boolean;
  /** 처음 포커스를 받을 곳. 기본은 제목(DR26). */
  getInitialFocus?: () => HTMLElement | null | undefined;
};

// 확인 대화상자(DS Dialog 카드, 화면정의서 DR26): 층 60, 폭 최대 440px, 진입 300ms 퇴장 250ms.
export function Dialog({ open, onClose, title, children, actions, role = "alertdialog", closeOnEscape = true, getInitialFocus }: DialogProps) {
  const titleId = useId();
  const bodyId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const portalRoot = useRef<HTMLDivElement>(null);

  // 닫히는 250ms 동안은 퇴장 애니메이션을 위해 그대로 둔다. 동작 줄이기면 바로 치운다.
  const [wasOpen, setWasOpen] = useState(open);
  const [exiting, setExiting] = useState(false);
  if (open !== wasOpen) {
    setWasOpen(open);
    setExiting(!open && !prefersReducedMotion());
  }
  useEffect(() => {
    if (!exiting) return;
    const timer = setTimeout(() => setExiting(false), EXIT_MS);
    return () => clearTimeout(timer);
  }, [exiting]);

  useModalLayer({
    open,
    containerRef: panel,
    onClose,
    closeOnEscape,
    getInitialFocus: () => getInitialFocus?.() ?? heading.current,
    // 포털 바깥 body 자식(앱 전체)을 막는다.
    getInertTargets: () => Array.from(document.body.children).filter((child) => child !== portalRoot.current && child.tagName !== "SCRIPT"),
  });

  if (!open && !exiting) return null;

  return createPortal(
    <div ref={portalRoot} data-testid="dialog-scrim" className="fixed inset-0 z-60 flex items-center justify-center bg-scrim p-space-base">
      <div
        ref={panel}
        role={role}
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={children ? bodyId : undefined}
        tabIndex={-1}
        className={cn(
          "flex w-[440px] max-w-full flex-col gap-space-base rounded-lg bg-surface p-space-lg shadow-sheet",
          exiting ? "motion-safe:animate-dialog-out" : "motion-safe:animate-dialog-in",
        )}
      >
        <h2 ref={heading} id={titleId} tabIndex={-1} className="m-0 font-head text-title text-text">
          {title}
        </h2>
        {children ? (
          <div id={bodyId} className="text-body text-text-secondary">
            {children}
          </div>
        ) : null}
        {actions ? <div className="flex justify-end gap-space-sm">{actions}</div> : null}
      </div>
    </div>,
    document.body,
  );
}
