"use client";

import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { StatePanel } from "@/components/ui/inline-alert";
import { askPath } from "@/lib/routes";

/**
 * 관리 전용 화면(KH-S05, KH-S07)을 열 수 없는 역할에게 보이는 중립 안내(화면정의서 "공통 상태와 접근 규칙").
 * 체험 계정은 공개 시연의 관리 화면 차단, MEMBER는 역할 제한이다. 둘 다 질의 화면으로 돌아가는 행동 하나.
 */
export function RestrictedScreen({ role, orgId }: { role: "MEMBER" | "DEMO"; orgId: string }) {
  const back = (
    <Link href={askPath(orgId)} className={buttonVariants()}>
      질의로 돌아가기
    </Link>
  );
  return (
    <div className="p-space-base md:p-space-lg">
      {role === "DEMO" ? (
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
