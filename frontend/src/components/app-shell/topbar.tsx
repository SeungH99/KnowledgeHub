"use client";

import Link from "next/link";
import { askPath } from "@/lib/routes";
import { Button, buttonVariants } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";

type Props = {
  orgId: string;
  title?: string;
  /** 탐색기: 상위 폴더로. 있으면 [새 대화] 대신 제목 앞에 둔다. */
  back?: { label: string; onClick: () => void; disabled?: boolean };
  drawerOpen: boolean;
  onOpenMenu: () => void;
};

// 768px 미만 위 막대(DS AppShell 카드): [메뉴 열기] 44px, 대화 제목(한 줄 말줄임, 새 대화면 비움), [새 대화] 44px. 높이 topbar-height 56px + safe-area.
export function Topbar({ orgId, title, back, drawerOpen, onOpenMenu }: Props) {
  return (
    <header
      data-shell="topbar"
      className="sticky top-0 z-10 flex min-h-topbar-height shrink-0 items-center gap-space-xs border-b border-border bg-surface px-1.5 pt-[env(safe-area-inset-top)] md:hidden"
    >
      <Button variant="ghost" size="icon" aria-label="메뉴 열기" aria-haspopup="dialog" aria-expanded={drawerOpen} onClick={onOpenMenu}>
        <Icon name="menu" />
      </Button>
      {back ? (
        <Button variant="ghost" size="icon" aria-label={back.label} disabled={back.disabled} onClick={back.onClick}>
          <Icon name="chevron-left" />
        </Button>
      ) : null}
      <p className="m-0 min-w-0 flex-1 truncate font-head text-title text-text">{title}</p>
      {back ? null : (
        <Link href={askPath(orgId)} aria-label="새 대화" className={buttonVariants({ variant: "ghost", size: "icon" })}>
          <Icon name="square-pen" />
        </Link>
      )}
    </header>
  );
}
