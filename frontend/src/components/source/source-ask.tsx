"use client";

import type { ComponentProps, ReactNode } from "react";
import { AskProvider } from "@/components/ask/use-ask";
import { SourceProvider, useSourceController } from "./source-provider";

type AskProps = Omit<ComponentProps<typeof AskProvider>, "onOpenCitation" | "children">;

function AskWithSource({ children, ...props }: AskProps & { children: ReactNode }) {
  const source = useSourceController();
  // 번호 표식과 출처 목록 항목을 누르면 출처 패널을 연다(이슈 15가 남겨 둔 `onOpenCitation` 자리).
  return (
    <AskProvider {...props} onOpenCitation={source.open}>
      {children}
    </AskProvider>
  );
}

/** 질의 상태(AskProvider) 위에 출처 패널의 열림 상태(SourceProvider)를 얹는다. 조직·사용자가 바뀌면 "확인 불가" 기억을 버린다. */
export function SourceAskProvider({ children, ...props }: AskProps & { children: ReactNode }) {
  return (
    <SourceProvider scope={`${props.orgId}:${props.userId}`}>
      <AskWithSource {...props}>{children}</AskWithSource>
    </SourceProvider>
  );
}
