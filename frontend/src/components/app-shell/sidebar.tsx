"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Organization, Session } from "@/lib/api/auth";
import { askPath } from "@/lib/routes";
import { Button, buttonVariants } from "@/components/ui/button";
import { retryHint } from "@/lib/api/failure";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { cn } from "@/lib/utils";
import { ConversationList, NAV_ITEM, NAV_ITEM_CURRENT } from "./conversation-list";
import { isCurrent, navItemsFor } from "./nav-items";
import { OrgSwitcher } from "./org-switcher";
import type { ConversationsState } from "./use-conversations";

export type SidebarProps = {
  session: Session;
  org: Organization;
  pathname: string;
  conversations: ConversationsState;
  currentConversationId: string | null;
  onSignOut: () => Promise<void>;
  onSwitchDemo: (account: string) => Promise<void>;
  /** 서랍 안일 때: 항목을 고르면 서랍을 닫는다. */
  onNavigate?: () => void;
  /** 서랍 안일 때만 [메뉴 닫기]를 보인다. */
  onClose?: () => void;
  /** 대화를 지웠다. 열려 있던 대화였으면 새 대화로 옮기는 일은 셸이 한다. 지운 뒤 포커스는 [새 대화]로 간다(DR28). */
  onConversationDeleted?: (id: string) => void;
  className?: string;
  /** 있으면 지난 대화 목록 자리에 대신 그린다(탐색기의 폴더 트리). */
  children?: ReactNode;
};

// DS Sidebar 카드(DR1): 위에서부터 워드마크, [새 대화], 지난 대화, 메뉴, 아래 조직 전환과 로그아웃. 항목은 모든 폭에서 44px다.
export function SidebarContent({ session, org, pathname, conversations, currentConversationId, onSignOut, onSwitchDemo, onNavigate, onClose, onConversationDeleted, className, children }: SidebarProps) {
  const newConversation = useRef<HTMLAnchorElement>(null);
  const [focusNew, setFocusNew] = useState(0);
  useEffect(() => {
    if (focusNew > 0) newConversation.current?.focus();
  }, [focusNew]);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutFailure, setSignOutFailure] = useState<string | null>(null);

  const menu = (
  <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
    {navItemsFor(org.role).map((item) => {
      const current = isCurrent(item, pathname, org.id);
      return (
        <li key={item.id}>
          <Link
            href={item.href(org.id)}
            onClick={onNavigate}
            aria-current={current ? "page" : undefined}
            className={cn(NAV_ITEM, current && NAV_ITEM_CURRENT)}
          >
            <Icon name={item.icon} />
            {item.label}
          </Link>
        </li>
      );
    })}
  </ul>
  );
  const extra = children ? (
    <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
  ) : (
    <ConversationList
      orgId={org.id}
      state={conversations}
      currentConversationId={currentConversationId}
      onNavigate={onNavigate}
      onDeleted={(id) => {
        onConversationDeleted?.(id);
        setFocusNew((value) => value + 1);
      }}
    />
  );

  return (
    <nav aria-label="주 메뉴" className={cn("flex h-full w-sidebar-width shrink-0 flex-col gap-5 border-r border-border bg-surface px-3 py-4", className)}>
      <div className="flex items-center justify-between px-2 pt-2 pb-1">
        <span className="font-head text-lg leading-none font-bold text-text">KnowledgeHub</span>
        {onClose ? (
          <Button variant="ghost" size="icon" aria-label="메뉴 닫기" onClick={onClose} className="-my-3">
            <Icon name="x" />
          </Button>
        ) : null}
      </div>
      <Link ref={newConversation} href={askPath(org.id)} onClick={onNavigate} className={cn(buttonVariants({ variant: "secondary" }), "w-full justify-start")}>
        <Icon name="square-pen" />
        새 대화
      </Link>
      {/* 탐색기 트리를 넘기면 메뉴 항목 아래에 둔다(SB 8, 9). 아니면 지난 대화 목록이 메뉴 위다. */}
      {children ? menu : null}
      {extra}
      {children ? null : menu}
      <div className="flex flex-col gap-1 border-t border-border pt-3">
        {signOutFailure ? (
          <InlineAlert variant="danger" title="로그아웃하지 못했습니다.">
            {signOutFailure}
          </InlineAlert>
        ) : null}
        <OrgSwitcher session={session} org={org} onSwitchDemo={onSwitchDemo} />
        <Button
          variant="ghost"
          busy={signingOut}
          onClick={async () => {
            setSigningOut(true);
            setSignOutFailure(null);
            try {
              await onSignOut();
            } catch (error) {
              setSignOutFailure(retryHint(error));
            } finally {
              setSigningOut(false);
            }
          }}
          className="justify-start px-2.5"
        >
          {signingOut ? null : <Icon name="log-out" />}
          로그아웃
        </Button>
      </div>
    </nav>
  );
}
