"use client";

import { createContext, useContext, useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { useOrg } from "@/components/app-shell/org-shell";
import { usePolling } from "@/hooks/use-polling";
import { UploadManager, anyLive, type UploadBatch } from "./upload-manager";

// 올리기 세션: 조직 화면 하나(/o/{orgId}/ 아래 모든 화면) 동안 UploadManager 하나를 들고 있다. 탐색기와 문서 상세를 오가도
// 전송 큐와 5초 조회가 이어지고 트레이가 같은 묶음을 보인다. 조직이나 사용자가 바뀌거나 화면 틀이 사라지면(로그아웃) 전송을 멈춘다.

type Session = { manager: UploadManager | null; batches: readonly UploadBatch[]; active: boolean };

const SessionContext = createContext<Session | null>(null);
const EMPTY: readonly UploadBatch[] = [];
const EMPTY_STORE = { subscribe: () => () => undefined, snapshot: () => EMPTY };

/** 이 틀 안에서 올리기 세션을 읽는다. 없으면 null(시험에서 탐색기만 그릴 때). */
export function useUploadSession(): Session | null {
  return useContext(SessionContext);
}

export function UploadSessionProvider({ children }: { children: ReactNode }) {
  const { org, session } = useOrg();
  const canUpload = org.role === "ADMIN" && (org.admin_scope ?? null) !== null;
  const [manager, setManager] = useState<UploadManager | null>(null);

  // 관리자는 효과 안에서 만든다. 정리에서 dispose하므로 렌더 중에 만들면 StrictMode의 정리가 살아 있는 관리자를 멈춘다.
  useEffect(() => {
    const created = new UploadManager({ orgId: org.id, userId: session.user_id });
    setManager(created);
    // 새로고침 복구(DR36): 저장해 둔 묶음 id를 서버 요약으로 되살린다. 세션이 시작할 때 한 번이다.
    if (canUpload) void created.restore();
    return () => {
      created.dispose();
      setManager(null);
    };
  }, [org.id, session.user_id, canUpload]);

  const store = useMemo(() => (manager ? { subscribe: manager.subscribe, snapshot: manager.getSnapshot } : EMPTY_STORE), [manager]);
  const batches = useSyncExternalStore(store.subscribe, store.snapshot, store.snapshot);
  const active = anyLive(batches);
  usePolling(() => manager?.poll(), active);

  const value = useMemo(() => ({ manager, batches, active }), [manager, batches, active]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
