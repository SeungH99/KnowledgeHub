import Link from "next/link";
import { useId, useState } from "react";
import { ApiError } from "@/lib/api/client";
import { retryHint } from "@/lib/api/failure";
import { deleteConversation } from "@/lib/api/queries";
import { askPath } from "@/lib/routes";
import { askCopy } from "@/components/ask/copy";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { InlineAlert } from "@/components/ui/inline-alert";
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
  /** 대화를 지웠다(서버에서 지워졌고 목록에서도 뺐다). 셸이 열려 있던 대화였으면 새 대화로 옮기고 [새 대화]로 포커스를 준다. */
  onDeleted?: (id: string) => void;
};

/** 지난 대화 자리. 서버 저장 대화 목록 첫 쪽을 보이고, 항목을 누르면 그 대화를 다시 열며, [삭제]는 확인을 받은 뒤 서버에서 바로 지운다(DR1-1, DR26). */
export function ConversationList({ orgId, state, currentConversationId, onNavigate, onDeleted }: Props) {
  const labelId = useId();
  const [pending, setPending] = useState<{ id: string; title: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  function close() {
    setPending(null);
    setFailure(null);
  }

  async function confirm() {
    if (!pending) return;
    setBusy(true);
    setFailure(null);
    try {
      try {
        await deleteConversation(orgId, pending.id);
      } catch (error) {
        // 이미 없는 대화(404)는 지워진 것과 같다. 목록에서 빼고 닫는다.
        if (!(error instanceof ApiError && error.status === 404)) throw error;
      }
      state.remove?.(pending.id);
      const id = pending.id;
      setPending(null);
      onDeleted?.(id);
    } catch (error) {
      setFailure(retryHint(error));
    } finally {
      setBusy(false);
    }
  }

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
              <li key={item.id} className={cn("flex items-center gap-0.5 rounded-md", current && NAV_ITEM_CURRENT)}>
                <Link
                  href={`${askPath(orgId)}/${item.id}`}
                  onClick={onNavigate}
                  aria-current={current ? "true" : undefined}
                  // 선택 표시(면, 굵기, 테두리)는 줄 전체(링크와 [삭제])가 한 번 그린다. 링크는 굵기와 면만 같이 두고 자기 테두리는 끈다.
                  className={cn(NAV_ITEM, "min-w-0 flex-1", current && [NAV_ITEM_CURRENT, "shadow-none! bg-transparent hover:bg-transparent"])}
                >
                  <span className="min-w-0 flex-1 truncate">{item.title}</span>
                </Link>
                <Button variant="ghost" size="icon" aria-label={askCopy.deleteLabel(item.title)} onClick={() => setPending({ id: item.id, title: item.title })}>
                  <Icon name="trash-2" />
                </Button>
              </li>
            );
          })}
        </ul>
      ) : null}
      <Dialog
        open={pending !== null}
        onClose={close}
        title={askCopy.deleteDialog.title}
        actions={
          <>
            <Button variant="secondary" onClick={close}>
              {askCopy.deleteDialog.cancel}
            </Button>
            <Button variant="danger" busy={busy} onClick={() => void confirm()}>
              {askCopy.deleteDialog.confirm}
            </Button>
          </>
        }
      >
        <p className="m-0">{askCopy.deleteDialog.body(pending?.title ?? "")}</p>
        {failure ? (
          <div className="mt-space-md">
            <InlineAlert variant="danger" title={askCopy.deleteDialog.failed}>
              {failure}
            </InlineAlert>
          </div>
        ) : null}
      </Dialog>
    </section>
  );
}
