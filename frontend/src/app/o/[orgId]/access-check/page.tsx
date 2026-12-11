"use client";

import Link from "next/link";
import { useOrg } from "@/components/app-shell/org-shell";
import { buttonVariants } from "@/components/ui/button";
import { StatePanel } from "@/components/ui/inline-alert";
import { useFocusOnMount } from "@/hooks/use-focus-on-mount";
import { askPath } from "@/lib/routes";

// KH-S07 접근 판정 확인 자리(판정 화면은 이후 이슈). 관리자가 아니면 화면정의서 공통 상태의 중립 안내를 보인다(역할 제한, 시연 차단).
export default function AccessCheckPage() {
  const { org } = useOrg();
  const title = useFocusOnMount<HTMLHeadingElement>(org.role === "ADMIN");

  if (org.role === "ADMIN") {
    return (
      <div className="flex flex-col gap-space-base p-space-base md:p-space-lg">
        <h1 ref={title} tabIndex={-1} className="m-0 font-head text-heading text-text outline-none">
          접근 판정 확인
        </h1>
      </div>
    );
  }

  const back = (
    <Link href={askPath(org.id)} className={buttonVariants()}>
      질의로 돌아가기
    </Link>
  );
  return (
    <div className="p-space-base md:p-space-lg">
      {org.role === "DEMO" ? (
        <StatePanel title="체험 계정에서는 관리 화면을 사용할 수 없습니다." action={back}>
          질의 화면에서 질문해 보세요. 문서 권한 판정 결과는 평가 리포트에서 볼 수 있습니다.
        </StatePanel>
      ) : (
        <StatePanel title="이 화면은 관리자만 사용할 수 있습니다." action={back}>
          이 조직에서는 질의 화면에서 문서에 질문할 수 있습니다.
        </StatePanel>
      )}
    </div>
  );
}
