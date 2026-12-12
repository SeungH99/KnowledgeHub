"use client";

import Link from "next/link";
import { useRef, useState, type FormEvent } from "react";
import { login, type Session } from "@/lib/api/auth";
import { loginPath } from "@/lib/routes";
import { Button, buttonVariants } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { InlineAlert } from "@/components/ui/inline-alert";
import { cn } from "@/lib/utils";
import { loginFailure } from "@/components/auth/login-screen";
import { askCopy } from "./copy";

type Props = {
  open: boolean;
  /** 로그인 화면으로 나갈 때 돌아올 주소. */
  returnTo: string;
  onSignedIn: (session: Session) => void;
};

/**
 * 질의 중 세션이 만료됐을 때 화면을 떠나지 않고 띄우는 제자리 로그인(DR11, DR28, DR29). 입력 칸이 있어 `dialog`이고 Esc로 닫히지 않는다:
 * 닫을 [취소]가 없고, 닫으면 로그인 없이는 쓸 수 없는 화면이 남는다. 열리면 첫 포커스는 비밀번호 칸이다.
 * 로그인하면 쓰던 질문이 입력창에 남고 자동으로 다시 보내지 않는다. 세션 응답에 로그인 ID가 없어 ID 칸은 비어 있다.
 */
export function SessionExpiredDialog({ open, returnTo, onSignedIn }: Props) {
  const password = useRef<HTMLInputElement>(null);
  const [username, setUsername] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{ title: string; body: string; attempt: number } | null>(null);

  // 다시 열릴 때마다 처음 모습으로: 앞 시도의 실패 알림과 입력을 남기지 않는다(비밀번호 칸은 대화상자와 함께 새로 그려진다).
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setFailure(null);
      setBusy(false);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      const session = await login(username, password.current?.value ?? "");
      setFailure(null);
      onSignedIn(session);
    } catch (error) {
      if (password.current) password.current.value = "";
      setFailure({ ...loginFailure(error), attempt: (failure?.attempt ?? 0) + 1 });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      role="dialog"
      closeOnEscape={false}
      onClose={() => undefined}
      title={askCopy.session.title}
      getInitialFocus={() => password.current}
    >
      <form onSubmit={submit} className="flex flex-col gap-space-md">
        <p className="m-0">{askCopy.session.body}</p>
        {failure ? (
          <InlineAlert key={failure.attempt} variant="danger" title={failure.title}>
            {failure.body}
          </InlineAlert>
        ) : null}
        <Field label={askCopy.session.username} autoComplete="username" required value={username} onChange={(event) => setUsername(event.target.value)} />
        <Field label={askCopy.session.password} type="password" autoComplete="current-password" required ref={password} />
        {/* 버튼도 폼 안에 둬야 Enter로 보내진다(입력 칸이 둘이라 버튼이 없으면 암묵적 제출이 일어나지 않는다). */}
        <div className="flex items-center justify-end gap-space-sm">
          <Link href={loginPath({ next: returnTo })} className={cn(buttonVariants({ variant: "ghost" }), "mr-auto")}>
            {askCopy.session.toLogin}
          </Link>
          <Button type="submit" busy={busy}>
            {askCopy.session.submit}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
