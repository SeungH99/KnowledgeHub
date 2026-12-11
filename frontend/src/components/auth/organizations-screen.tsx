"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import type { Organization } from "@/lib/api/auth";
import { askPath, loginPath } from "@/lib/routes";
import { useSession } from "@/lib/session";
import { useFocusOnMount } from "@/hooks/use-focus-on-mount";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { AuthFrame } from "./auth-frame";
import { NoOrganization } from "./no-organization";
import { useSignOut } from "./use-sign-out";

// KH-S02 조직 선택(화면정의서): 서버가 돌려준 소속 조직만, 이름과 내 역할. 고르면 목록을 서버에서 다시 받아 소속이 남아 있을 때만 들어간다.
export function OrganizationsScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const sessionApi = useSession();
  const [revoked, setRevoked] = useState(params.get("revoked") === "1");
  const [choosing, setChoosing] = useState<string | null>(null);

  const organizations = sessionApi.status === "authenticated" ? sessionApi.session.organizations : null;
  const noOrganization = organizations !== null && organizations.length === 0;
  const title = useFocusOnMount<HTMLHeadingElement>(!noOrganization);
  // 사이드바 조직 전환으로 왔을 때만 현재 조직과 [취소]가 있다.
  const switching = params.get("from") === "switch";
  const currentId = switching ? params.get("current") : null;

  useEffect(() => {
    if (sessionApi.status === "anonymous") router.replace(loginPath({ expired: sessionApi.expired }));
  }, [sessionApi, router]);

  async function choose(organization: Organization) {
    setChoosing(organization.id);
    try {
      const fresh = await sessionApi.refresh();
      if (!fresh) return;
      if (fresh.organizations.some((item) => item.id === organization.id)) router.push(askPath(organization.id));
      else setRevoked(true);
    } finally {
      setChoosing(null);
    }
  }

  const signOut = useSignOut();

  return (
    <AuthFrame
      headerAction={
        // 조직이 없으면 안내 아래의 [로그아웃] 하나만 둔다(같은 이름의 버튼이 둘이 되지 않게).
        noOrganization ? undefined : (
          <Button variant="ghost" onClick={() => void signOut.signOut()}>
            <Icon name="log-out" />
            로그아웃
          </Button>
        )
      }
    >
      <h1 ref={title} tabIndex={-1} className="m-0 self-start font-head text-heading text-text outline-none">
        조직 선택
      </h1>
      {signOut.failure ? (
        <InlineAlert variant="danger" title="로그아웃하지 못했습니다.">
          {signOut.failure}
        </InlineAlert>
      ) : null}
      {revoked ? (
        <InlineAlert variant="info" title="선택한 조직을 더 이상 사용할 수 없습니다.">
          목록을 새로 불러왔습니다. 다른 조직을 선택해 주세요.
        </InlineAlert>
      ) : null}
      {sessionApi.status === "loading" ? (
        <div aria-busy="true" className="flex flex-col gap-space-sm">
          {[0, 1].map((row) => (
            <div key={row} className="flex min-h-16 flex-col gap-space-sm rounded-md border border-border bg-surface px-4 py-3.5">
              <Skeleton className={row === 0 ? "w-2/5" : "w-1/3"} />
              <Skeleton className="h-2.5 w-1/4" />
            </div>
          ))}
        </div>
      ) : null}
      {sessionApi.status === "error" ? (
        <div className="flex flex-col items-start gap-space-md">
          <InlineAlert variant="danger" title="조직 목록을 불러오지 못했습니다.">
            잠시 뒤 다시 시도해 주세요.
          </InlineAlert>
          <Button onClick={() => void sessionApi.retry()}>
            <Icon name="rotate-cw" />
            다시 시도
          </Button>
        </div>
      ) : null}
      {noOrganization ? <NoOrganization onSignOut={signOut.signOut} /> : null}
      {organizations && organizations.length > 0 ? (
        <ul className="m-0 flex list-none flex-col gap-space-sm p-0">
          {organizations.map((organization) => {
            const current = organization.id === currentId;
            return (
              <li key={organization.id}>
                <Button
                  variant="secondary"
                  busy={choosing === organization.id}
                  aria-current={current ? "true" : undefined}
                  onClick={() => (current ? router.push(askPath(organization.id)) : void choose(organization))}
                  className={cn("h-auto min-h-16 w-full justify-between px-4 py-2.5 text-left whitespace-normal", current && "bg-surface-muted")}
                >
                  <span className="flex flex-col gap-0.5 leading-tight">
                    <span>{organization.name}</span>
                    <span className="text-caption font-normal text-text-secondary">{organization.role}</span>
                  </span>
                  {current ? <span className="text-caption font-normal text-text-secondary">현재 조직</span> : <Icon name="chevron-right" />}
                </Button>
              </li>
            );
          })}
        </ul>
      ) : null}
      {switching && currentId && organizations && organizations.length > 0 ? (
        <Button variant="secondary" className="self-start" onClick={() => router.push(askPath(currentId))}>
          취소
        </Button>
      ) : null}
      <div aria-live="polite" className="sr-only">
        {sessionApi.status === "loading" ? "조직 목록을 불러오는 중" : ""}
      </div>
    </AuthFrame>
  );
}
