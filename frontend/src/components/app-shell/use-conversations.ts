"use client";

import { useCallback, useEffect, useState } from "react";
import { fetchConversations, type ConversationSummary } from "@/lib/api/auth";

export type ConversationsState = {
  status: "loading" | "ready" | "error";
  items: ConversationSummary[];
  retry: () => void;
};

type Loaded = { orgId: string; userId: string; status: "ready" | "error"; items: ConversationSummary[] };

/**
 * 사이드바의 지난 대화 첫 쪽(최근 순). 조직이 바뀌면 이전 조직의 목록은 바로 비우고 이전 요청을 중단하며,
 * 늦게 도착한 응답은 지금 조직과 같을 때만 반영한다(화면정의서 "공통 상태와 접근 규칙"). 같은 조직 안에서 사용자가 바뀌어도(체험 계정 전환) 같다.
 */
export function useConversations(orgId: string, userId: string): ConversationsState {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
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
  }, [orgId, userId, attempt]);

  const retry = useCallback(() => {
    setLoaded(null);
    setAttempt((value) => value + 1);
  }, []);

  if (!loaded || loaded.orgId !== orgId || loaded.userId !== userId) return { status: "loading", items: [], retry };
  return { status: loaded.status, items: loaded.items, retry };
}
