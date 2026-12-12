"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { fetchConversations, type ConversationSummary } from "@/lib/api/auth";

export type ConversationsState = {
  status: "loading" | "ready" | "error";
  items: ConversationSummary[];
  retry: () => void;
  /** 로딩 표시 없이 다시 읽는다(질의 화면이 새 대화나 순서를 반영한다). 실패하면 지금 목록을 그대로 둔다. */
  reload?: () => void;
  /** 삭제한 대화를 목록에서 바로 뺀다. */
  remove?: (id: string) => void;
};

/** 훅이 돌려주는 모양: 목록 상태에 갱신 함수가 늘 있다. */
export type ConversationsHandle = ConversationsState & Required<Pick<ConversationsState, "reload" | "remove">>;

type Loaded = { orgId: string; userId: string; status: "ready" | "error"; items: ConversationSummary[] };

/**
 * 사이드바의 지난 대화 첫 쪽(최근 순). 조직이 바뀌면 이전 조직의 목록은 바로 비우고 이전 요청을 중단하며,
 * 늦게 도착한 응답은 지금 조직과 같을 때만 반영한다(화면정의서 "공통 상태와 접근 규칙"). 같은 조직 안에서 사용자가 바뀌어도(체험 계정 전환) 같다.
 * enabled가 false면 읽지 않는다(목록을 다른 곳에서 읽어 넘겨 주는 앱 셸).
 */
export function useConversations(orgId: string, userId: string, options: { enabled?: boolean } = {}): ConversationsHandle {
  const enabled = options.enabled ?? true;
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [attempt, setAttempt] = useState(0);
  const reloadController = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    fetchConversations(orgId, controller.signal)
      .then((page) => {
        if (!controller.signal.aborted) setLoaded({ orgId, userId, status: "ready", items: page.results });
      })
      .catch(() => {
        // 중단은 오류가 아니다. 새 조직이나 다시 시도가 이미 새 요청을 냈다.
        if (!controller.signal.aborted) setLoaded({ orgId, userId, status: "error", items: [] });
      });
    return () => controller.abort();
  }, [orgId, userId, attempt, enabled]);

  const retry = useCallback(() => {
    setLoaded(null);
    setAttempt((value) => value + 1);
  }, []);

  const reload = useCallback(() => {
    reloadController.current?.abort();
    const controller = new AbortController();
    reloadController.current = controller;
    fetchConversations(orgId, controller.signal)
      .then((page) => {
        if (!controller.signal.aborted) setLoaded({ orgId, userId, status: "ready", items: page.results });
      })
      .catch(() => undefined);
  }, [orgId, userId]);

  useEffect(() => () => reloadController.current?.abort(), [orgId, userId]);

  const remove = useCallback((id: string) => {
    setLoaded((previous) => (previous ? { ...previous, items: previous.items.filter((item) => item.id !== id) } : previous));
  }, []);

  if (!loaded || loaded.orgId !== orgId || loaded.userId !== userId) return { status: "loading", items: [], retry, reload, remove };
  return { status: loaded.status, items: loaded.items, retry, reload, remove };
}
