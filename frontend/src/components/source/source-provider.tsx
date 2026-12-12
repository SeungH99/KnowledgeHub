"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import type { CitationTarget, OpenCitation } from "@/components/ask/answer-view";
import type { CitationItem } from "@/lib/api/queries";
import { SOURCE_PARAM, sourceParam } from "./source-model";
import { SourceStatusContext, type SourceStatus } from "./source-status";

// 출처 패널(KH-S06)의 열림 상태. 열림은 주소 `?source={turnId}.{citationId}`에 남고(화면정의서 DR21, eng 3회차 D22) 뒤로 가기로 닫힌다.
// 패널이 무엇을 보이는지는 호스트가 주소와 대화로 풀고, 근거 자체는 열 때마다 서버에 다시 묻는다(캐시 없음). 이 제공자는 주소 바꾸기와
// "확인 불가"로 바뀐 출처의 기억만 맡는다. 답의 번호 표식과 출처 목록은 SourceStatusContext로 이를 읽는다.

export type SourceController = {
  /** 주소의 `source` 값. 닫혀 있으면 null. */
  current: string | null;
  /** 출처를 열 때마다 오른다. 같은 출처를 다시 눌러도 패널이 다시 조회한다(DR8). */
  nonce: number;
  /** 번호 표식이나 출처 목록 항목을 누를 때마다 오른다. 이미 열린 패널도 제목으로 포커스를 옮긴다(이전·다음은 옮기지 않는다). */
  opens: number;
  /** 번호 표식과 출처 목록 항목을 눌렀다(#15의 `onOpenCitation` 확장 자리). */
  open: OpenCitation;
  /** 패널의 [이전]·[다음]. 주소만 바꾼다(한 번 더 뒤로 가기가 필요 없게 replace). */
  go: (turnId: string, citation: CitationItem) => void;
  close: () => void;
  /** 풀 수 없는 주소 값(없는 턴, 답변 없음, 모르는 인용)을 지운다. 대화는 그대로다. */
  clearInvalid: () => void;
  /** 이 출처의 근거를 지금 확인할 수 있는가. 확인 불가로 바뀌면 답의 표식과 목록이 따라 바뀐다. */
  report: (turnId: string, citationId: string, available: boolean) => void;
  /** 연 번호 표식이나 목록 항목. 닫으면 포커스가 돌아간다. */
  trigger: RefObject<HTMLElement | null>;
};

const SourceControllerContext = createContext<SourceController | null>(null);

export function useSourceController(): SourceController {
  const value = useContext(SourceControllerContext);
  if (!value) throw new Error("useSourceController는 SourceProvider 안에서만 쓸 수 있습니다.");
  return value;
}
/** 제공자가 없는 화면(시험, 다른 화면)에서는 null이다. */
export const useOptionalSourceController = () => useContext(SourceControllerContext);

const keyOf = (turnId: string | null, citationId: string) => `${turnId ?? ""}.${citationId}`;

function withSource(pathname: string, search: URLSearchParams | null, value: string | null): string {
  const params = new URLSearchParams(search?.toString() ?? "");
  if (value) params.set(SOURCE_PARAM, value);
  else params.delete(SOURCE_PARAM);
  const text = params.toString();
  return text ? `${pathname}?${text}` : pathname;
}

type Props = {
  /** 조직과 사용자. 바뀌면 "확인 불가" 기억을 버린다(앞 계정의 근거 상태가 남지 않게). */
  scope: string;
  children: ReactNode;
};

export function SourceProvider({ scope, children }: Props) {
  const router = useRouter();
  const pathname = usePathname() ?? "";
  const search = useSearchParams();
  const current = search?.get(SOURCE_PARAM) ?? null;
  const [nonce, setNonce] = useState(0);
  const [opens, setOpens] = useState(0);
  const [unavailable, setUnavailable] = useState<ReadonlySet<string>>(new Set());
  const [lastScope, setLastScope] = useState(scope);
  const trigger = useRef<HTMLElement | null>(null);
  /** 이 화면이 연 기록이 남아 있는가. 있으면 닫을 때 뒤로 가서 기록을 쌓지 않는다. */
  const pushed = useRef(false);

  if (scope !== lastScope) {
    setLastScope(scope);
    setUnavailable(new Set());
  }

  useEffect(() => {
    if (!current) pushed.current = false;
  }, [current]);

  const navigate = useCallback(
    (value: string, mode: "push" | "replace") => {
      const url = withSource(pathname, search, value);
      if (mode === "push") {
        pushed.current = true;
        router.push(url, { scroll: false });
      } else router.replace(url, { scroll: false });
    },
    [pathname, search, router],
  );

  const open = useCallback(
    (target: CitationTarget) => {
      if (!target.turnId) return;
      trigger.current = target.trigger;
      setNonce((value) => value + 1);
      setOpens((value) => value + 1);
      navigate(sourceParam(target.turnId, target.citation.id), current ? "replace" : "push");
    },
    [navigate, current],
  );

  const go = useCallback(
    (turnId: string, citation: CitationItem) => {
      setNonce((value) => value + 1);
      navigate(sourceParam(turnId, citation.id), "replace");
    },
    [navigate],
  );

  const close = useCallback(() => {
    if (pushed.current) {
      pushed.current = false;
      router.back();
    } else router.replace(withSource(pathname, search, null), { scroll: false });
  }, [router, pathname, search]);

  const clearInvalid = useCallback(() => router.replace(withSource(pathname, search, null), { scroll: false }), [router, pathname, search]);

  const report = useCallback((turnId: string, citationId: string, available: boolean) => {
    const key = keyOf(turnId, citationId);
    setUnavailable((previous) => {
      if (previous.has(key) === !available) return previous;
      const next = new Set(previous);
      if (available) next.delete(key);
      else next.add(key);
      return next;
    });
  }, []);

  const controller = useMemo<SourceController>(() => ({ current, nonce, opens, open, go, close, clearInvalid, report, trigger }), [current, nonce, opens, open, go, close, clearInvalid, report]);
  const status = useMemo<SourceStatus>(
    () => ({
      isActive: (turnId, citationId) => current !== null && current === keyOf(turnId, citationId),
      isUnavailable: (turnId, citationId) => unavailable.has(keyOf(turnId, citationId)),
    }),
    [current, unavailable],
  );

  return (
    <SourceControllerContext.Provider value={controller}>
      <SourceStatusContext.Provider value={status}>{children}</SourceStatusContext.Provider>
    </SourceControllerContext.Provider>
  );
}
