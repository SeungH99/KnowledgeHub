"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Organization, Session } from "@/lib/api/auth";
import { useMediaQuery } from "@/hooks/use-media-query";
import { cn } from "@/lib/utils";
import { Overlay } from "./overlay";
import { Rail } from "./rail";
import { SidebarContent } from "./sidebar";
import { Topbar } from "./topbar";
import { useConversations } from "./use-conversations";

export type AppShellProps = {
  session: Session;
  org: Organization;
  /** chat: 사이드바 배치(DR21). explorer: 1280px 이상에서도 레일 64 + 트리 280 (문서 관리 화면 예외, DR31). */
  variant?: "chat" | "explorer";
  /** 768px 미만 위 막대 제목(대화 제목, 탐색기는 현재 폴더). */
  topbarTitle?: string;
  /** explorer 변형의 트리 자리. 탐색기 이슈가 채운다. */
  treeSlot?: ReactNode;
  onSignOut: () => Promise<void>;
  onSwitchDemo: (account: string) => Promise<void>;
  children: ReactNode;
};

const CONVERSATION_PATH = /^\/o\/[^/]+\/ask\/([^/?#]+)/;

// 앱 셸(DS AppShell 카드, 화면정의서 DR21·DR31): 1280px 이상 사이드바 256, 768~1279 레일 64 + 펼치면 덮는 서랍, 768 미만 위 막대 + 서랍.
// 구역은 사이드바 nav("주 메뉴"), 본문 main, 첫 Tab은 "본문으로 건너뛰기"(DR23).
export function AppShell({ session, org, variant = "chat", topbarTitle, treeSlot, onSignOut, onSwitchDemo, children }: AppShellProps) {
  const pathname = usePathname() ?? "";
  const [drawerOpen, setDrawerOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const conversations = useConversations(org.id);
  const wide = useMediaQuery("(min-width: 1280px)");
  const currentConversationId = CONVERSATION_PATH.exec(pathname)?.[1] ?? null;

  // 열린 채 1280px 이상으로 넓히면 서랍을 닫고 펼친 사이드바로 바꾼다(탐색기는 레일이 계속 있어 닫지 않는다).
  useEffect(() => {
    if (wide && variant === "chat") setDrawerOpen(false);
  }, [wide, variant]);

  const sidebarProps = { session, org, pathname, conversations, currentConversationId, onSignOut, onSwitchDemo };

  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-space-sm focus:left-space-sm focus:z-70 focus:inline-flex focus:min-h-touch-target focus:items-center focus:rounded-md focus:border focus:border-border-control focus:bg-surface focus:px-space-base focus:font-medium focus:text-text focus:no-underline focus:shadow-raised"
      >
        본문으로 건너뛰기
      </a>
      <div ref={root} className="flex h-dvh flex-col md:flex-row">
        <Topbar orgId={org.id} title={topbarTitle} drawerOpen={drawerOpen} onOpenMenu={() => setDrawerOpen(true)} />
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
          <div data-slot="explorer-tree" className="hidden w-tree-collapsed-width shrink-0 border-r border-border bg-surface md:block xl:w-tree-width">
            {treeSlot}
          </div>
        ) : null}
        <main data-shell="main" id="main" tabIndex={-1} className={cn("min-w-0 flex-1 overflow-y-auto outline-none")}>
          {children}
        </main>
      </div>
      <Overlay
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        side="left"
        label="메뉴"
        className={variant === "chat" ? "xl:hidden" : undefined}
        getInertTargets={() => Array.from(root.current?.children ?? [])}
      >
        <SidebarContent {...sidebarProps} className="w-full border-r-0" onClose={() => setDrawerOpen(false)} onNavigate={() => setDrawerOpen(false)} />
      </Overlay>
    </>
  );
}
