"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Organization, Session } from "@/lib/api/auth";
import { useMediaQuery } from "@/hooks/use-media-query";
import { SkipLink } from "@/components/ui/skip-link";
import { cn } from "@/lib/utils";
import { Overlay } from "./overlay";
import { Rail } from "./rail";
import { SidebarContent } from "./sidebar";
import { Topbar } from "./topbar";
import { useConversations, type ConversationsState } from "./use-conversations";

export type AppShellProps = {
  session: Session;
  org: Organization;
  /** chat: 사이드바 배치(DR21). explorer: 1280px 이상에서도 레일 64 + 트리 280 (문서 관리 화면 예외, DR31). */
  variant?: "chat" | "explorer";
  /** 768px 미만 위 막대 제목(대화 제목, 탐색기는 현재 폴더). */
  topbarTitle?: string;
  /** explorer 변형의 트리 자리(768px 이상). 탐색기가 채운다. */
  treeSlot?: ReactNode;
  /** 1280px 이상에서 트리를 56px로 접은 상태. */
  treeCollapsed?: boolean;
  /** 768px 미만 위 막대의 [뒤로](탐색기: 상위 폴더). 있으면 [새 대화]는 그리지 않는다. */
  topbarBack?: { label: string; onClick: () => void; disabled?: boolean };
  /** 768px 미만 메뉴 서랍 안에서 지난 대화 목록 자리에 들어갈 것(탐색기 트리). 서랍을 닫는 함수를 받는다. */
  menuExtra?: (close: () => void) => ReactNode;
  /** 메뉴 서랍이 열리고 닫힐 때 알린다(탐색기가 트리가 보이는지 안다). */
  onMenuDrawerChange?: (open: boolean) => void;
  /** 지난 대화 목록을 밖에서 읽어 넘길 때(질의 화면이 같은 목록을 갱신한다). 없으면 셸이 직접 읽는다. */
  conversations?: ConversationsState;
  /** 사이드바에서 대화를 지웠다. */
  onConversationDeleted?: (id: string) => void;
  /** 본문(main) 오른쪽 자리. 출처 패널(KH-S06): 1280px 이상은 옆 `aside`, 미만은 덮는 시트 층이다. 이 안의 층은 `data-shell-root`의 자식들을 inert로 막는다. */
  aside?: ReactNode;
  onSignOut: () => Promise<void>;
  onSwitchDemo: (account: string) => Promise<void>;
  children: ReactNode;
};

const CONVERSATION_PATH = /^\/o\/[^/]+\/ask\/([^/?#]+)/;

// 앱 셸(DS AppShell 카드, 화면정의서 DR21·DR31): 1280px 이상 사이드바 256, 768~1279 레일 64 + 펼치면 덮는 서랍, 768 미만 위 막대 + 서랍.
// 구역은 사이드바 nav("주 메뉴"), 본문 main, 첫 Tab은 "본문으로 건너뛰기"(DR23).
export function AppShell({ session, org, variant = "chat", topbarTitle, treeSlot, treeCollapsed = false, topbarBack, menuExtra, onMenuDrawerChange, conversations: providedConversations, onConversationDeleted, aside, onSignOut, onSwitchDemo, children }: AppShellProps) {
  const pathname = usePathname() ?? "";
  const [drawerOpen, setDrawerOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const ownConversations = useConversations(org.id, session.user_id, { enabled: !providedConversations });
  const conversations = providedConversations ?? ownConversations;
  const wide = useMediaQuery("(min-width: 1280px)");
  useEffect(() => onMenuDrawerChange?.(drawerOpen), [drawerOpen, onMenuDrawerChange]);
  const currentConversationId = CONVERSATION_PATH.exec(pathname)?.[1] ?? null;

  // 열린 채 1280px 이상으로 넓히면 서랍을 닫고 펼친 사이드바로 바꾼다(탐색기는 레일이 계속 있어 닫지 않는다).
  useEffect(() => {
    if (wide && variant === "chat") setDrawerOpen(false);
  }, [wide, variant]);

  const sidebarProps = { session, org, pathname, conversations, currentConversationId, onConversationDeleted, onSignOut, onSwitchDemo };

  return (
    <>
      <SkipLink />
      <div ref={root} data-shell-root className="flex h-dvh flex-col md:flex-row">
        <Topbar orgId={org.id} title={topbarTitle} back={topbarBack} drawerOpen={drawerOpen} onOpenMenu={() => setDrawerOpen(true)} />
        {variant === "chat" ? (
          <div data-shell="sidebar" className="z-10 hidden xl:flex">
            <SidebarContent {...sidebarProps} />
          </div>
        ) : null}
        <Rail
          role={org.role}
          orgId={org.id}
          pathname={pathname}
          expanded={drawerOpen}
          onExpand={() => setDrawerOpen(true)}
          className={variant === "chat" ? "hidden md:max-xl:flex" : "hidden md:flex"}
        />
        {variant === "explorer" ? (
          <div data-slot="explorer-tree" className={cn("hidden w-tree-collapsed-width shrink-0 border-r border-border bg-surface md:block", treeCollapsed ? "xl:w-tree-collapsed-width" : "xl:w-tree-width")}>
            {treeSlot}
          </div>
        ) : null}
        <main data-shell="main" id="main" tabIndex={-1} className={cn("min-w-0 flex-1 overflow-y-auto outline-none")}>
          {children}
        </main>
        {aside}
      </div>
      <Overlay
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        side="left"
        label="메뉴"
        className={variant === "chat" ? "xl:hidden" : undefined}
        getInertTargets={() => Array.from(root.current?.children ?? [])}
      >
        <SidebarContent {...sidebarProps} className="w-full border-r-0" onClose={() => setDrawerOpen(false)} onNavigate={() => setDrawerOpen(false)}>
          {menuExtra?.(() => setDrawerOpen(false))}
        </SidebarContent>
      </Overlay>
    </>
  );
}
