"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { landingPath } from "@/lib/routes";
import { useSession } from "@/lib/session";

// 처음 주소("/")는 화면이 없다. 세션과 소속 조직 수로 갈 곳만 정한다: 세션 없음은 로그인, 1곳은 질의, 여러 곳(또는 0곳)은 조직 선택.
export default function Home() {
  const router = useRouter();
  const session = useSession();

  useEffect(() => {
    if (session.status === "anonymous") router.replace("/login");
    else if (session.status === "authenticated") router.replace(landingPath(session.session) ?? "/organizations");
  }, [session, router]);

  if (session.status === "error") {
    return (
      <div className="flex flex-col items-start gap-space-md p-space-lg">
        <p className="m-0 text-text">서버에 연결하지 못했습니다. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.</p>
        <Button onClick={() => void session.retry()}>
          <Icon name="rotate-cw" />
          다시 시도
        </Button>
      </div>
    );
  }
  return (
    <div role="status" className="p-space-lg text-text-secondary">
      불러오는 중
    </div>
  );
}
