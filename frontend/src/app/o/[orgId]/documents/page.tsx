"use client";

import { useOrg } from "@/components/app-shell/org-shell";
import { useFocusOnMount } from "@/hooks/use-focus-on-mount";

// KH-S04 문서 탐색기 자리. 트리와 목록은 탐색기 이슈가 채운다. 메뉴 이름은 ADMIN "문서 관리", MEMBER·DEMO "문서"(DR34).
export default function DocumentsPage() {
  const { org } = useOrg();
  const title = useFocusOnMount<HTMLHeadingElement>();
  return (
    <div className="flex flex-col gap-space-base p-space-base md:p-space-lg">
      <h1 ref={title} tabIndex={-1} className="m-0 font-head text-heading text-text outline-none">
        {org.role === "ADMIN" ? "문서 관리" : "문서"}
      </h1>
    </div>
  );
}
