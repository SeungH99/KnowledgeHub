import Link from "next/link";
import { useId } from "react";
import { askPath } from "@/lib/routes";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { ConversationsState } from "./use-conversations";

// 사이드바 항목 공통 모양(DS Sidebar 카드): 높이 44px, 현재 항목은 면 + 굵기 600 + border-control 1px 안쪽 테두리. 면 색만으로 알리지 않는다.
export const NAV_ITEM =
  "flex min-h-touch-target items-center gap-space-sm rounded-md px-2.5 text-text-secondary no-underline hover:bg-background hover:text-text";
export const NAV_ITEM_CURRENT =
  "bg-surface-muted font-semibold text-text shadow-[inset_0_0_0_1px_var(--color-border-control)] hover:bg-surface-muted";

type Props = {
  orgId: string;
  state: ConversationsState;
  currentConversationId: string | null;
  /** 서랍 안일 때: 대화를 고르면 서랍을 닫는다. */
  onNavigate?: () => void;
};

/** 지난 대화 자리. 서버 저장 대화 목록 첫 쪽을 보인다. [삭제]와 다시 열기는 질의 화면 이슈에서 더한다. */
export function ConversationList({ orgId, state, currentConversationId, onNavigate }: Props) {
  const labelId = useId();
  return (
    <section aria-labelledby={labelId} className="flex min-h-0 flex-1 flex-col gap-1">
      <p id={labelId} className="m-0 px-2 pb-1 text-label text-text-muted">
        지난 대화
      </p>
      {state.status === "loading" ? (
        <div aria-busy="true" className="flex flex-col gap-3 px-2.5 py-2">
          <Skeleton className="w-4/5" />
          <Skeleton className="w-3/5" />
          <Skeleton className="w-2/3" />
        </div>
      ) : null}
      {state.status === "error" ? (
        <div className="flex flex-col items-start gap-space-sm px-2">
          <p className="m-0 text-caption text-text-secondary">지난 대화를 불러오지 못했습니다.</p>
          <Button variant="ghost" onClick={state.retry}>
            <Icon name="rotate-cw" />
            다시 시도
          </Button>
        </div>
      ) : null}
      {state.status === "ready" && state.items.length === 0 ? (
        <p className="m-0 px-2.5 text-caption text-text-secondary">지난 대화가 없습니다. 질문하면 여기에 남습니다.</p>
      ) : null}
      {state.status === "ready" && state.items.length > 0 ? (
        <ul className="m-0 flex min-h-0 list-none flex-col gap-0.5 overflow-y-auto p-0">
          {state.items.map((item) => {
            const current = item.id === currentConversationId;
            return (
              <li key={item.id}>
                <Link
                  href={`${askPath(orgId)}/${item.id}`}
                  onClick={onNavigate}
                  aria-current={current ? "true" : undefined}
                  className={cn(NAV_ITEM, current && NAV_ITEM_CURRENT)}
                >
                  <span className="min-w-0 flex-1 truncate">{item.title}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
