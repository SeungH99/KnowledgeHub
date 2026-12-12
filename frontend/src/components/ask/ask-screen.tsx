"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useRef } from "react";
import { FolderPickerDialog, useFolderPickerStore } from "@/components/explorer/folder-picker";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { askCopy } from "./copy";
import { Composer } from "./composer";
import { FirstScreen } from "./first-screen";
import { ScopeChip } from "./scope-chip";
import { SessionExpiredDialog } from "./session-dialog";
import { TurnView } from "./turn-view";
import { useAsk } from "./use-ask";

/** 질의 화면(KH-S03)의 본문: 대화 열과 아래 고정 입력창. 상태는 AskProvider가 갖는다. */
export function AskScreen() {
  const ask = useAsk();
  const pathname = usePathname() ?? "";
  const search = useSearchParams()?.toString() ?? "";
  const heading = useRef<HTMLHeadingElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const picker = useFolderPickerStore(ask.orgId, ask.pickerOpen, ask.userId);

  // 대화를 열면 제목으로, [새 대화]로 돌아오거나 예시 질문·폴더 칩을 고르면 입력창으로 포커스를 옮긴다.
  useEffect(() => {
    if (ask.headingFocus > 0) heading.current?.focus();
  }, [ask.headingFocus]);
  useEffect(() => {
    if (ask.composerFocus > 0) ask.composerRef.current?.focus();
  }, [ask.composerFocus, ask.composerRef]);

  // 새 턴이나 새 결과가 생기면 대화 열 맨 아래로(움직임 없이). 마지막 턴이 화면보다 길면(발췌 목록 등) 그 턴의 머리(질문과 띠)가 보이게 맞춘다.
  const last = ask.turns[ask.turns.length - 1];
  const lastState = last ? `${last.key}:${last.body.kind}` : "";
  useEffect(() => {
    const node = scroller.current;
    if (!node) return;
    const turns = node.querySelectorAll<HTMLElement>("[data-turn]");
    const latest = turns[turns.length - 1];
    if (latest && latest.offsetHeight > node.clientHeight - 24) {
      node.scrollTop += latest.getBoundingClientRect().top - node.getBoundingClientRect().top - 16;
    } else node.scrollTop = node.scrollHeight;
  }, [ask.turns.length, lastState]);

  const showFirst = ask.turns.length === 0 && (ask.opening === "idle" || ask.opening === "missing");
  const canReload = ask.conversationId !== null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* 답변 도착, 단계, 실패는 처음부터 있는 이 두 영역으로 알린다. 새로 그려지는 띠에 live 역할을 달면 스크린리더가 놓친다. */}
      <div role="status" aria-live="polite" className="sr-only">
        {ask.polite}
      </div>
      <div role="alert" className="sr-only">
        {ask.alertText}
      </div>

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
        <div className={cn("mx-auto flex min-h-full max-w-answer-max flex-col gap-space-xl px-space-base py-space-lg md:px-space-xl", showFirst && "justify-center")}>
          {ask.isDemo ? <p className="m-0 rounded-md bg-info-bg px-3.5 py-3 text-info-text">{askCopy.demoNotice}</p> : null}

          {ask.opening === "loading" ? (
            <div aria-busy="true" aria-label={askCopy.loadingConversation} className="flex flex-col gap-space-md">
              <Skeleton className="w-1/3 self-end" />
              <Skeleton className="w-full" />
              <Skeleton className="w-5/6" />
            </div>
          ) : null}

          {ask.opening === "error" ? (
            <div className="flex flex-col items-start gap-space-md">
              <InlineAlert variant="danger" title={askCopy.openFailed.title} />
              <Button variant="secondary" onClick={ask.retryOpen}>
                <Icon name="rotate-cw" />
                {askCopy.openFailed.retry}
              </Button>
            </div>
          ) : null}

          {ask.opening === "missing" ? (
            <InlineAlert variant="info" title={askCopy.failure.conversation_missing.title}>
              {askCopy.failure.conversation_missing.body}
            </InlineAlert>
          ) : null}

          {showFirst ? (
            <FirstScreen
              orgId={ask.orgId}
              isAdmin={ask.isAdmin}
              seeds={ask.seeds}
              seedsFailed={ask.seedsFailed}
              folders={ask.folders}
              noDocuments={ask.noDocuments}
              onSeed={ask.chooseSeed}
              onFolder={ask.chooseFolder}
              focus={ask.opening === "idle"}
            />
          ) : null}

          {ask.turns.length > 0 ? (
            <>
              <h1 ref={heading} tabIndex={-1} className="sr-only outline-none">
                {askCopy.heading}
              </h1>
              {ask.turns.map((turn) => (
                <TurnView
                  key={turn.key}
                  turn={turn}
                  seeds={ask.seeds ?? []}
                  onSeed={ask.chooseSeed}
                  onOpenCitation={ask.openCitation}
                  onRetry={ask.retry}
                  onReload={ask.reloadConversation}
                  onWiden={ask.widen}
                  canReload={canReload}
                />
              ))}
            </>
          ) : null}
        </div>
      </div>

      <div className="z-10 shrink-0 pt-space-sm pb-[max(var(--spacing-space-base),env(safe-area-inset-bottom))]">
        <div className="mx-auto max-w-answer-max px-space-base md:px-space-xl">
          <Composer
            value={ask.draft}
            onChange={ask.setDraft}
            onSubmit={ask.submit}
            locked={ask.locked}
            error={ask.inputError}
            textareaRef={ask.composerRef}
            scope={<ScopeChip scope={ask.scope} onOpenPicker={ask.openPicker} onClear={ask.clearScope} />}
          />
        </div>
      </div>

      <FolderPickerDialog
        open={ask.pickerOpen}
        title={askCopy.scopePicker.title}
        treeLabel={askCopy.scopePicker.treeLabel}
        confirmLabel={askCopy.scopePicker.confirm}
        cancelLabel={askCopy.scopePicker.cancel}
        store={picker.store}
        ensureChildren={picker.ensureChildren}
        retryChildren={picker.retryChildren}
        retryRoot={picker.retryRoot}
        onClose={ask.closePicker}
        onConfirm={(folderId) => {
          const node = picker.store.nodes[folderId]?.folder;
          if (node) ask.setScopeFolder({ folderId: node.id, name: node.name });
        }}
      />
      <SessionExpiredDialog open={ask.sessionDialogOpen} returnTo={search ? `${pathname}?${search}` : pathname} onSignedIn={ask.signedIn} />
    </div>
  );
}
