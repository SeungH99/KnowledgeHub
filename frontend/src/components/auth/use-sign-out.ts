"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { retryHint } from "@/lib/api/failure";
import { useSession } from "@/lib/session";

/** 로그아웃하고 로그인 화면으로 간다. 실패하면 그 자리에 남고 failure에 복구 안내를 준다(예외를 던지지 않는다). */
export function useSignOut() {
  const router = useRouter();
  const session = useSession();
  const [failure, setFailure] = useState<string | null>(null);

  async function signOut() {
    setFailure(null);
    try {
      await session.signOut();
      router.replace("/login");
    } catch (error) {
      setFailure(retryHint(error));
    }
  }
  return { signOut, failure };
}
