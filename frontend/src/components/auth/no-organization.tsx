"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { useFocusOnMount } from "@/hooks/use-focus-on-mount";

/** 로그인은 됐지만 소속 조직이 0곳(KH-S01·S02 공통). role 없이 h2(tabindex -1)로 포커스를 옮겨 한 번만 읽히게 한다. */
export function NoOrganization({ onSignOut }: { onSignOut: () => Promise<void> }) {
  const title = useFocusOnMount<HTMLHeadingElement>();
  const [busy, setBusy] = useState(false);

  return (
    <div className="flex flex-col gap-space-md">
      <div className="flex flex-col gap-space-sm">
        <h2 ref={title} tabIndex={-1} className="m-0 font-head text-title text-text">
          사용할 수 있는 조직이 없습니다.
        </h2>
        <p className="m-0 text-caption text-text-secondary">이 계정은 아직 어느 조직에도 속해 있지 않습니다. 조직 관리자에게 소속 추가를 요청해 주세요.</p>
      </div>
      <Button
        variant="secondary"
        busy={busy}
        className="self-start"
        onClick={async () => {
          setBusy(true);
          try {
            await onSignOut();
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? null : <Icon name="log-out" />}
        로그아웃
      </Button>
    </div>
  );
}
