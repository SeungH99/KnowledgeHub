import type { ReactNode } from "react";
import { SkipLink } from "@/components/ui/skip-link";

/** 로그인과 조직 선택의 틀. 앱 셸 없이 워드마크만 두고(사이드바와 메뉴 없음), 본문은 가운데 한 열 최대 448px다. */
export function AuthFrame({ children, headerAction }: { children: ReactNode; headerAction?: ReactNode }) {
  return (
    <div className="min-h-dvh bg-background">
      <SkipLink />
      <header className="flex items-center justify-between px-4 py-space-md sm:px-space-lg sm:py-space-base">
        <span className="font-head text-lg leading-none font-bold text-text">KnowledgeHub</span>
        {headerAction}
      </header>
      <main id="main" tabIndex={-1} className="mx-auto flex max-w-[448px] flex-col gap-5 px-4 pt-6 pb-space-lg outline-none sm:px-space-lg sm:pt-10">
        {children}
      </main>
    </div>
  );
}
