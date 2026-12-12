"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, NetworkError } from "@/lib/api/client";
import { DEMO_ACCOUNTS, demoLogin, login, type Session } from "@/lib/api/auth";
import { landingPath, safeNext } from "@/lib/routes";
import { useSession } from "@/lib/session";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { InlineAlert } from "@/components/ui/inline-alert";
import { cn } from "@/lib/utils";
import { AuthFrame } from "./auth-frame";
import { NoOrganization } from "./no-organization";
import { useSignOut } from "./use-sign-out";

type Failure = { title: string; body: string };

// 화면정의서 KH-S01 문구. 계정이 있는지 알 수 없게 같은 문구로 덮고, 서버·연결 문제는 비밀번호 탓으로 돌리지 않는다.
export function loginFailure(error: unknown): Failure {
  if (error instanceof ApiError && error.status === 429) return { title: "로그인 시도가 너무 많습니다.", body: "잠시 뒤 다시 시도해 주세요." };
  // 백엔드가 아이디·비밀번호가 틀렸을 때 내는 코드는 401 AUTH_REQUIRED 하나다. CSRF 거절(403)이나 입력 형식(400)은 비밀번호 탓이 아니다.
  if (error instanceof ApiError && error.code === "AUTH_REQUIRED") {
    return { title: "로그인하지 못했습니다.", body: "로그인 ID와 비밀번호를 확인한 뒤 다시 입력해 주세요." };
  }
  return { title: "서버에 연결하지 못했습니다.", body: "인터넷 연결을 확인한 뒤 다시 로그인해 주세요." };
}

function demoFailure(error: unknown): Failure {
  if (error instanceof NetworkError || (error instanceof ApiError && (error.status >= 500 || error.code === "UNKNOWN"))) {
    return { title: "서버에 연결하지 못했습니다.", body: "인터넷 연결을 확인한 뒤 다시 시도해 주세요." };
  }
  return { title: "체험 계정으로 들어가지 못했습니다.", body: "잠시 뒤 다시 시도해 주세요." };
}

export function LoginScreen({ demoEnabled }: { demoEnabled: boolean }) {
  const router = useRouter();
  const params = useSearchParams();
  const sessionApi = useSession();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<{ username?: string; password?: string }>({});
  const [failure, setFailure] = useState<{ failure: Failure; attempt: number } | null>(null);
  const [busy, setBusy] = useState<"password" | string | null>(null);
  const idField = useRef<HTMLInputElement>(null);
  const passwordField = useRef<HTMLInputElement>(null);
  const navigating = useRef(false);
  const signOut = useSignOut();

  const next = params.get("next");
  const expired = params.get("expired") === "1" || (sessionApi.status === "anonymous" && sessionApi.expired);
  const session = sessionApi.status === "authenticated" ? sessionApi.session : null;

  function goTo(signedIn: Session, how: "push" | "replace") {
    const target = safeNext(next, signedIn) ?? landingPath(signedIn);
    if (target) router[how](target);
  }

  // 이미 로그인한 방문자는 이 화면 없이 권한 범위의 첫 화면으로 간다. 직접 로그인한 경우는 submit이 이미 이동한다.
  useEffect(() => {
    if (session && !navigating.current) goTo(session, "replace");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session]);

  async function enter(run: () => Promise<Session>, key: string, describe: (error: unknown) => Failure) {
    setBusy(key);
    setFailure(null);
    try {
      const signedIn = await run();
      navigating.current = true;
      sessionApi.signIn(signedIn);
      goTo(signedIn, "push");
    } catch (error) {
      setPassword("");
      setFailure({ failure: describe(error), attempt: (failure?.attempt ?? 0) + 1 });
    } finally {
      setBusy(null);
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const next: typeof errors = {};
    if (!username.trim()) next.username = "로그인 ID를 입력해 주세요.";
    if (!password) next.password = "비밀번호를 입력해 주세요.";
    setErrors(next);
    if (next.username) return idField.current?.focus();
    if (next.password) return passwordField.current?.focus();
    await enter(() => login(username, password), "password", loginFailure);
  }

  // 세션을 확인하는 동안과 이미 로그인한 방문자(곧 이동)에게는 폼을 보이지 않는다.
  if (sessionApi.status === "loading" || (session && landingPath(session) !== null)) {
    return (
      <AuthFrame>
        <h1 className="m-0 font-head text-heading text-text">로그인</h1>
      </AuthFrame>
    );
  }

  // 조직이 없는 계정은 이동하지 않고 이 화면에서 알린다.
  if (session && landingPath(session) === null) {
    return (
      <AuthFrame>
        <h1 className="m-0 font-head text-heading text-text">로그인</h1>
        {signOut.failure ? (
          <InlineAlert variant="danger" title="로그아웃하지 못했습니다.">
            {signOut.failure}
          </InlineAlert>
        ) : null}
        <NoOrganization onSignOut={signOut.signOut} />
      </AuthFrame>
    );
  }

  return (
    <AuthFrame>
      <h1 className="m-0 font-head text-heading text-text">로그인</h1>
      {expired ? (
        <InlineAlert variant="info" title="로그인이 만료되었습니다.">
          다시 로그인하면 보던 화면으로 돌아갑니다.
        </InlineAlert>
      ) : null}
      {demoEnabled ? <p className="m-0 text-caption text-text-muted">가상 회사의 사내 규정으로 만든 시연입니다. 체험 계정을 골라 질문해 보세요.</p> : null}
      {demoEnabled ? (
        <section aria-labelledby="demo-heading" className="flex flex-col gap-space-sm">
          <h2 id="demo-heading" className="m-0 mb-0.5 font-head text-title text-text">
            체험 계정
          </h2>
          {DEMO_ACCOUNTS.map((account) => (
            <Button
              key={account.account}
              variant="secondary"
              busy={busy === account.account}
              disabled={busy !== null && busy !== account.account}
              onClick={() => void enter(() => demoLogin(account.account), account.account, demoFailure)}
              className="h-auto min-h-16 w-full flex-col items-start gap-1 px-4 py-2.5 text-left whitespace-normal"
            >
              <span>{account.label}</span>
              <span className="text-caption font-normal text-text-secondary">{account.visible}</span>
            </Button>
          ))}
        </section>
      ) : null}
      {demoEnabled ? (
        <div className="flex items-center gap-3 text-caption text-text-muted before:h-px before:flex-1 before:bg-border after:h-px after:flex-1 after:bg-border">또는</div>
      ) : null}
      {failure ? (
        <InlineAlert key={failure.attempt} variant="danger" title={failure.failure.title} focusOnMount>
          {failure.failure.body}
        </InlineAlert>
      ) : null}
      <form noValidate onSubmit={onSubmit} className={cn("flex flex-col gap-4", demoEnabled && "gap-3")}>
        <Field
          ref={idField}
          label="로그인 ID"
          autoComplete="username"
          autoFocus
          required
          value={username}
          error={errors.username}
          onChange={(event) => setUsername(event.target.value)}
        />
        <Field
          ref={passwordField}
          label="비밀번호"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          error={errors.password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Button type="submit" busy={busy === "password"} className="w-full">
          {busy === "password" ? "로그인 중" : "로그인"}
        </Button>
      </form>
      <div aria-live="polite" className="sr-only">
        {busy === "password" ? "로그인 중" : busy ? "체험 계정으로 들어가는 중" : ""}
      </div>
    </AuthFrame>
  );
}
