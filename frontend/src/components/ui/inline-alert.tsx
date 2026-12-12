"use client";

import { cva, type VariantProps } from "class-variance-authority";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Icon, type IconName } from "./icon";

// DS InlineAlert 카드: 오류, 완료, 중립 안내. 늘 글자와 아이콘을 함께 쓴다. 토스트는 쓰지 않는다.
const band = cva("flex items-start gap-space-md rounded-md px-3.5 py-3", {
  variants: {
    variant: {
      danger: "bg-danger-bg text-danger-text",
      success: "border border-border bg-surface text-success",
      info: "bg-info-bg text-info-text",
    },
  },
});

const ICON: Record<NonNullable<VariantProps<typeof band>["variant"]>, IconName> = {
  danger: "triangle-alert",
  success: "circle-check",
  info: "info",
};

export type InlineAlertProps = {
  variant: NonNullable<VariantProps<typeof band>["variant"]>;
  /** 굵은 첫 줄. */
  title: string;
  children?: ReactNode;
  /** 화면이 바뀌며 나타나 포커스를 받아야 할 때(예: 로그인 실패). 그러면 role=alert 대신 tabindex=-1 + aria-labelledby만 둔다(두 번 읽힘 방지). */
  focusOnMount?: boolean;
  className?: string;
};

export function InlineAlert({ variant, title, children, focusOnMount = false, className }: InlineAlertProps) {
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (focusOnMount) ref.current?.focus();
  }, [focusOnMount]);

  // 오류만 alert, 안내와 완료는 polite status. 포커스를 옮기는 띠는 role을 빼고 제목으로 이름을 단다.
  const announce = focusOnMount ? {} : { role: variant === "danger" ? "alert" : "status" };
  const focusable = focusOnMount ? { tabIndex: -1, "aria-labelledby": titleId } : {};

  return (
    <div ref={ref} {...announce} {...focusable} className={cn(band({ variant }), className)}>
      <Icon name={ICON[variant]} size="lg" className="mt-0.5" />
      <div className="flex flex-col gap-0.5">
        <strong id={titleId} className="font-medium">
          {title}
        </strong>
        {children ? <span>{children}</span> : null}
      </div>
    </div>
  );
}

/** 화면 전체를 대신하는 중립 상태(역할 제한, 시연 차단): h1 + 설명 + 행동 하나. h1이 포커스를 받는다. */
export function StatePanel({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);

  return (
    <div className="flex max-w-answer-max flex-col items-start gap-space-md">
      <h1 ref={heading} tabIndex={-1} className="m-0 font-head text-heading text-text">
        {title}
      </h1>
      {children ? <p className="m-0 text-text-secondary">{children}</p> : null}
      {action}
    </div>
  );
}
