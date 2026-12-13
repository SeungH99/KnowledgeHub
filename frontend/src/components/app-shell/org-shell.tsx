"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { createContext, useContext, useEffect, useRef, type ReactNode } from "react";
import { demoLogin, type Organization, type Session } from "@/lib/api/auth";
import { askPath, landingPath, loginPath } from "@/lib/routes";
import { useSession } from "@/lib/session";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { ExplorerFrame } from "@/components/explorer/explorer-frame";
import { ExplorerProvider } from "@/components/explorer/use-explorer";
import { UploadSessionProvider } from "@/components/upload/upload-session";
import { useAsk } from "@/components/ask/use-ask";
import { SourcePanelHost } from "@/components/source/source-host";
import { SourceAskProvider } from "@/components/source/source-ask";
import { AppShell, type AppShellProps } from "./app-shell";
import { useConversations } from "./use-conversations";

type ShellProps = Pick<AppShellProps, "session" | "org" | "onSignOut" | "onSwitchDemo">;

/**
 * 사이드바 배치(질의, 문서 상세, 접근 판정 확인)의 틀. 지난 대화 목록을 여기서 읽어 사이드바와 질의 화면이 같이 쓴다(새 대화가 맨 위에 생기고
 * 삭제한 대화가 바로 빠진다). 질의 상태는 이 틀 안의 AskProvider가 갖고 /ask 와 /ask/{id} 두 주소가 나눠 쓴다.
 */
function ChatFrame({ children, ...shellProps }: ShellProps & { children: ReactNode }) {
  const { org, session } = shellProps;
  const conversations = useConversations(org.id, session.user_id);
  return (
    <SourceAskProvider orgId={org.id} userId={session.user_id} role={org.role} conversations={conversations}>
      <ChatShell {...shellProps} conversations={conversations}>
        {children}
      </ChatShell>
    </SourceAskProvider>
  );
}

function ChatShell({ children, conversations, ...shellProps }: ShellProps & { conversations: ReturnType<typeof useConversations>; children: ReactNode }) {
  const ask = useAsk();
  const router = useRouter();
  return (
    <AppShell
      {...shellProps}
      variant="chat"
      topbarTitle={ask.title ?? undefined}
      conversations={conversations}
      // 출처 패널(KH-S06): 질의 화면 주소의 `source`가 가리키는 인용을 본문 오른쪽에 연다. 그 밖의 화면에서는 아무것도 그리지 않는다.
      aside={<SourcePanelHost />}
      // 열려 있던 대화를 지우면 새 대화로 옮긴다. 다른 대화를 지웠으면 화면은 그대로다.
      onConversationDeleted={(id) => {
        if (ask.conversationId === id) router.push(askPath(shellProps.org.id));
      }}
    >
      {children}
    </AppShell>
  );
}

type OrgContextValue = { org: Organization; session: Session };
export const OrgContext = createContext<OrgContextValue | null>(null);

/** 조직 안 화면이 현재 조직과 사용자를 읽는다. OrgShell 안에서만 쓴다. */
export function useOrg(): OrgContextValue {
  const value = useContext(OrgContext);
  if (!value) throw new Error("useOrg는 OrgShell 안에서만 쓸 수 있습니다.");
  return value;
}

/**
 * /o/{orgId}/ 아래 모든 화면의 틀과 가드(화면정의서 "공통 상태와 접근 규칙").
 * 세션이 없으면 로그인으로(복귀 위치를 기억), 소속이 아닌 조직이면 존재를 알리지 않고 조직 선택으로 보낸다.
 * 문서 관리 화면(탐색기)은 사이드바 대신 레일 + 트리 자리 배치를 쓴다(DR31).
 */
export function OrgShell({ orgId, children }: { orgId: string; children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname() ?? "";
  const search = useSearchParams().toString();
  const sessionApi = useSession();
  const leaving = useRef(false);

  const session = sessionApi.status === "authenticated" ? sessionApi.session : null;
  const org = session?.organizations.find((item) => item.id === orgId) ?? null;

  // 다른 조직 화면으로 옮겨 왔으면 가드를 다시 켠다.
  useEffect(() => {
    leaving.current = false;
  }, [orgId]);

  useEffect(() => {
    if (leaving.current) return;
    if (sessionApi.status === "anonymous") {
      router.replace(loginPath({ next: search ? `${pathname}?${search}` : pathname, expired: sessionApi.expired }));
    } else if (session && !org) {
      router.replace("/organizations?revoked=1");
    }
  }, [sessionApi.status, session, org, router, pathname, search, sessionApi]);

  if (sessionApi.status === "error") {
    return (
      <div className="mx-auto flex max-w-[448px] flex-col items-start gap-space-md p-space-lg">
        <InlineAlert variant="danger" title="서버에 연결하지 못했습니다.">
          인터넷 연결을 확인한 뒤 다시 시도해 주세요.
        </InlineAlert>
        <Button onClick={() => void sessionApi.retry()}>
          <Icon name="rotate-cw" />
          다시 시도
        </Button>
      </div>
    );
  }

  if (!session || !org) {
    return (
      <div role="status" className="p-space-lg text-text-secondary">
        {sessionApi.status === "loading" ? "불러오는 중" : ""}
      </div>
    );
  }

  // 탐색기 틀(레일 + 트리)은 문서 목록(/documents)과 편집기(/documents/{id}/edit, 트리 56 접힘)만 쓴다. 문서 상세(/documents/{id})는 질의 화면과 같은 사이드바 배치다(SB-KH-S05).
  const path = pathname.replace(/\/+$/, "");
  const isEditor = new RegExp(`^/o/${orgId}/documents/[^/]+/edit$`).test(path);
  const variant = path === `/o/${orgId}/documents` || isEditor ? "explorer" : "chat";

  const shellProps = {
    session,
    org,
    onSignOut: async () => {
      // 직접 나가는 것이라 가드가 "보던 화면으로 돌아가기" 주소를 붙이지 않게 한다.
      leaving.current = true;
      try {
        await sessionApi.signOut();
      } catch (error) {
        leaving.current = false;
        throw error;
      }
      router.replace("/login");
    },
    onSwitchDemo: async (account: string) => {
      const signedIn = await demoLogin(account);
      // 새 계정의 소속에 지금 조직이 없으면 이동하는 동안 가드가 이를 철회로 읽고 조직 선택으로 보내지 않게 한다.
      // 같은 조직 안의 전환은 조직 주소가 안 바뀌어 가드를 다시 켤 계기가 없으므로 끄지 않는다(이후 세션 만료 가드가 살아 있어야 한다).
      if (!signedIn.organizations.some((item) => item.id === orgId)) leaving.current = true;
      sessionApi.signIn(signedIn);
      router.push(landingPath(signedIn) ?? "/organizations");
    },
  };

  return (
    <OrgContext.Provider value={{ org, session }}>
      {/* 올리기 세션은 탐색기와 문서 상세 같은 조직 안 화면 전환 위에 하나다. 전송 큐와 조회가 화면 이동에 끊기지 않는다. */}
      <UploadSessionProvider>
        {variant === "explorer" ? (
          // 탐색기는 폴더 트리 상태를 셸(트리 칸, 위 막대)과 본문이 나누므로 셸 바깥에 둔다.
          <ExplorerProvider editor={isEditor}>
            <ExplorerFrame {...shellProps} editor={isEditor}>
              {children}
            </ExplorerFrame>
          </ExplorerProvider>
        ) : (
          <ChatFrame {...shellProps}>{children}</ChatFrame>
        )}
      </UploadSessionProvider>
    </OrgContext.Provider>
  );
}
