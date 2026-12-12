"use client";

import { useEffect, useRef, type RefObject } from "react";

// 덮는 층(서랍, 시트, 대화상자) 공통 동작(DR23, DR28): 열면 안으로 포커스, Tab은 안에서 돈다, Esc로 닫는다, 뒤 내용은 inert,
// 닫으면 연 컨트롤로 포커스가 돌아간다.
const FOCUSABLE = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled]):not([type=hidden])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(",");

// 열린 층의 쌓임 순서. 맨 위 층만 Esc, Tab, 포커스 가둠을 처리한다(서랍 위에 대화상자가 뜨면 대화상자만 반응한다).
const stack: symbol[] = [];

export function focusableWithin(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (element) => !element.hidden && !element.closest("[inert],[hidden]"),
  );
}

export type ModalLayerOptions = {
  open: boolean;
  containerRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  /** false면 Esc로 닫지 않는다(세션 만료 대화상자: 닫을 [취소]가 없다). */
  closeOnEscape?: boolean;
  /** 열릴 때 포커스를 받을 곳. 없으면 층 자체(tabindex -1). */
  getInitialFocus?: () => HTMLElement | null | undefined;
  /** 열린 동안 inert로 막을 뒤 내용. 이미 inert인 요소는 건드리지 않는다. */
  getInertTargets?: () => Element[];
};

export function useModalLayer({ open, containerRef, onClose, closeOnEscape = true, getInitialFocus, getInertTargets }: ModalLayerOptions) {
  // 콜백은 렌더마다 바뀔 수 있다. 효과를 다시 돌리면 포커스가 튀므로 ref로 읽는다.
  const latest = useRef({ onClose, closeOnEscape, getInitialFocus, getInertTargets });
  latest.current = { onClose, closeOnEscape, getInitialFocus, getInertTargets };

  useEffect(() => {
    const container = containerRef.current;
    if (!open || !container) return;

    const layer = Symbol("modal-layer");
    stack.push(layer);
    const isTop = () => stack[stack.length - 1] === layer;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const added: Element[] = [];
    for (const target of latest.current.getInertTargets?.() ?? []) {
      if (target === container || target.contains(container) || target.hasAttribute("inert")) continue;
      target.setAttribute("inert", "");
      added.push(target);
    }

    (latest.current.getInitialFocus?.() ?? container).focus();

    function onKeyDown(event: KeyboardEvent) {
      if (!isTop()) return;
      // 층 안의 컨트롤(체험 계정 메뉴 등)이 Esc를 먼저 처리했으면 층은 닫지 않는다.
      if (event.defaultPrevented) return;
      if (event.key === "Escape" && latest.current.closeOnEscape) {
        event.preventDefault();
        latest.current.onClose();
        return;
      }
      if (event.key !== "Tab" || !container) return;
      const items = focusableWithin(container);
      if (items.length === 0) {
        event.preventDefault();
        container.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (event.shiftKey && (active === first || active === container || !container.contains(active))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || !container.contains(active))) {
        event.preventDefault();
        first.focus();
      }
    }

    function onFocusIn(event: FocusEvent) {
      if (isTop() && container && event.target instanceof Node && !container.contains(event.target)) {
        (focusableWithin(container)[0] ?? container).focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("focusin", onFocusIn);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("focusin", onFocusIn);
      stack.splice(stack.indexOf(layer), 1);
      for (const target of added) target.removeAttribute("inert");
      if (opener?.isConnected) opener.focus();
    };
  }, [open, containerRef]);
}
