"use client";

import Link from "next/link";
import type { Role } from "@/lib/api/auth";
import { askPath } from "@/lib/routes";
import { buttonVariants } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { cn } from "@/lib/utils";
import { isCurrent, navItemsFor } from "./nav-items";
import { RailTip } from "./rail-tip";

export const CURRENT_ICON_BUTTON = "bg-surface-muted text-text shadow-[inset_0_0_0_1px_var(--color-border-control)]";

type RailProps = {
  role: Role;
  orgId: string;
  pathname: string;
  onExpand: () => void;
  expanded: boolean;
  /** 폭별 표시(hidden md:max-xl:flex 등)는 셸이 정한다. */
  className?: string;
};

// DS AppShell 카드의 접힌 레일: 폭 64px(rail-width), 44px 아이콘 버튼 사이 8px, 글자가 없으므로 aria-label이 이름이다.
export function Rail({ role, orgId, pathname, onExpand, expanded, className }: RailProps) {
  return (
    <nav
      data-shell="rail"
      aria-label="주 메뉴"
      className={cn(
        "z-10 w-rail-width shrink-0 flex-col items-center gap-space-sm border-r border-border bg-surface px-2.5 py-space-md",
        className,
      )}
    >
      <RailTip label="사이드바 펼치기">
        <button
          type="button"
          aria-label="사이드바 펼치기"
          aria-haspopup="dialog"
          aria-expanded={expanded}
          onClick={onExpand}
          className={buttonVariants({ variant: "ghost", size: "icon" })}
        >
          <Icon name="panel-left" />
        </button>
      </RailTip>
      <RailTip label="새 대화">
        <Link href={askPath(orgId)} aria-label="새 대화" className={buttonVariants({ variant: "secondary", size: "icon" })}>
          <Icon name="square-pen" />
        </Link>
      </RailTip>
      <hr className="my-1.5 w-8 border-0 border-t border-border" />
      {navItemsFor(role).map((item) => {
        const current = isCurrent(item, pathname, orgId);
        return (
          <RailTip key={item.id} label={item.label}>
            <Link
              href={item.href(orgId)}
              aria-label={item.label}
              aria-current={current ? "page" : undefined}
              className={cn(buttonVariants({ variant: "ghost", size: "icon" }), current && CURRENT_ICON_BUTTON)}
            >
              <Icon name={item.icon} />
            </Link>
          </RailTip>
        );
      })}
    </nav>
  );
}
