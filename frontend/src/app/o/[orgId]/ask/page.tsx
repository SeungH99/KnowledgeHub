"use client";

import { useFocusOnMount } from "@/hooks/use-focus-on-mount";

// KH-S03 질의 화면 자리. 대화 열, 입력창, 출처 패널은 질의 화면 이슈가 채운다.
export default function AskPage() {
  const title = useFocusOnMount<HTMLHeadingElement>();
  return (
    <div className="mx-auto flex max-w-answer-max flex-col gap-space-base px-space-base py-space-2xl md:px-space-xl">
      <h1 ref={title} tabIndex={-1} className="m-0 font-head text-display text-text outline-none">
        내가 볼 수 있는 사내 규정에 근거해 답합니다
      </h1>
    </div>
  );
}
