import { Suspense, type ReactNode } from "react";
import { OrgShell } from "@/components/app-shell/org-shell";

// /o/{orgId}/ 아래 모든 화면의 앱 셸과 가드. 조직 id는 주소에서 받고 소속 여부는 세션 응답으로 판정한다.
export default async function OrgLayout({ children, params }: { children: ReactNode; params: Promise<{ orgId: string }> }) {
  const { orgId } = await params;
  return (
    <Suspense>
      <OrgShell orgId={orgId}>{children}</OrgShell>
    </Suspense>
  );
}
