"use client";

import { useEffect, useId, type KeyboardEvent, type ReactNode, type Ref } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { askCopy } from "./copy";

type Props = {
  value: string;
  onChange: (value: string) => void;
  /** Enter 또는 [질문]. 빈 입력과 길이 검사는 부르는 쪽이 하고 결과를 error로 돌려준다. */
  onSubmit: () => void;
  /** 답변을 만드는 동안(진행 중 1건) 잠근다. */
  locked: boolean;
  /** 입력창 아래 오류 문장(빈 입력, 길이 초과). */
  error: string | null;
  /** 입력창 바로 위 범위 칩 자리(DR42). */
  scope: ReactNode;
  textareaRef?: Ref<HTMLTextAreaElement>;
};

// DS Composer: surface 면, border-control 테두리, radius-lg, shadow-raised. 보이는 라벨이 없고 숨김 라벨 "질문"이 있다(DR29 예외).
// 잠금은 disabled가 아니라 readonly + aria-disabled라 포커스를 잃지 않는다(a11y 검토). [질문]은 이 화면의 primary 하나.
export function Composer({ value, onChange, onSubmit, locked, error, scope, textareaRef }: Props) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const lockedId = `${id}-locked`;

  // 입력이 길어지면 늘어난다(최대 높이는 CSS). 값이 바뀔 때마다 한 번 맞춘다.
  useEffect(() => {
    const field = document.getElementById(id);
    if (field instanceof HTMLTextAreaElement) {
      field.style.height = "auto";
      field.style.height = `${field.scrollHeight}px`;
    }
  }, [id, value]);

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey) return;
    // 한글 조합을 확정하는 Enter는 보내기가 아니다. 브라우저에 따라 isComposing 대신 keyCode 229로 온다.
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    if (!locked) onSubmit();
  }

  const describedBy = [error ? errorId : null, locked ? lockedId : null, hintId].filter(Boolean).join(" ");

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (!locked) onSubmit();
      }}
      className="flex flex-col gap-1.5"
    >
      {scope}
      <label htmlFor={id} className="sr-only">
        {askCopy.composerLabel}
      </label>
      <div className={cn("flex items-end gap-space-sm rounded-lg border border-border-control py-1.5 pr-1.5 pl-3.5 shadow-raised", locked ? "bg-background" : "bg-surface", error && "border-danger-text")}>
        <textarea
          id={id}
          ref={textareaRef}
          rows={1}
          value={value}
          readOnly={locked}
          aria-disabled={locked ? true : undefined}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          placeholder={locked ? askCopy.lockedPlaceholder : askCopy.placeholder}
          onChange={(event) => {
            if (!locked) onChange(event.target.value);
          }}
          onKeyDown={onKeyDown}
          className="max-h-40 min-h-[42px] flex-1 resize-none border-0 bg-transparent py-[9px] font-sans text-body text-text outline-none placeholder:text-text-muted"
        />
        <Button type="submit" aria-disabled={locked ? true : undefined} className={cn(locked && "cursor-not-allowed opacity-45")}>
          {askCopy.submit}
        </Button>
      </div>
      <p id={errorId} role="alert" className="m-0 text-caption text-danger-text empty:hidden">
        {error}
      </p>
      <p id={hintId} className="m-0 text-[12px] leading-snug text-text-muted">
        {askCopy.hint}
      </p>
      {locked ? (
        <p id={lockedId} className="sr-only">
          {askCopy.lockedPlaceholder}
        </p>
      ) : null}
    </form>
  );
}
