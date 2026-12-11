"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, onUnauthorized } from "./api/client";
import { fetchSession, logout, type Session } from "./api/auth";

export type SessionState =
  | { status: "loading" }
  // expired: 로그인한 뒤 어떤 요청이 401을 받았다(세션 만료). 처음 온 방문자나 로그아웃한 사람은 false.
  | { status: "anonymous"; expired: boolean }
  | { status: "authenticated"; session: Session }
  | { status: "error" };

type SessionApi = SessionState & {
  /** 로그인·체험 로그인 응답을 그대로 받아들인다. */
  signIn: (session: Session) => void;
  signOut: () => Promise<void>;
  /** 서버에서 소속 조직 목록을 다시 읽는다(철회 확인). */
  refresh: () => Promise<Session | null>;
  retry: () => Promise<void>;
};

const SessionContext = createContext<SessionApi | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<SessionState>({ status: "loading" });
  const current = useRef(state);
  current.current = state;

  const load = useCallback(async (): Promise<Session | null> => {
    try {
      const session = await fetchSession();
      setState(session ? { status: "authenticated", session } : { status: "anonymous", expired: false });
      return session;
    } catch {
      setState({ status: "error" });
      return null;
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(
    () =>
      onUnauthorized(() => {
        if (current.current.status === "authenticated") setState({ status: "anonymous", expired: true });
      }),
    [],
  );

  const api = useMemo<SessionApi>(
    () => ({
      ...state,
      signIn: (session) => setState({ status: "authenticated", session }),
      signOut: async () => {
        try {
          await logout();
        } catch (error) {
          // 서버가 이미 세션이 없다고 하면(401) 로그아웃된 것과 같다. 연결 실패는 호출한 쪽이 알린다.
          if (!(error instanceof ApiError && error.status === 401)) throw error;
        }
        setState({ status: "anonymous", expired: false });
      },
      refresh: load,
      retry: async () => {
        setState({ status: "loading" });
        await load();
      },
    }),
    [state, load],
  );

  return <SessionContext.Provider value={api}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionApi {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession은 SessionProvider 안에서만 쓸 수 있습니다.");
  return value;
}
