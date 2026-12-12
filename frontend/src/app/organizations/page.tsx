import { Suspense } from "react";
import { OrganizationsScreen } from "@/components/auth/organizations-screen";

export const metadata = { title: "조직 선택 · KnowledgeHub AI" };

export default function OrganizationsPage() {
  return (
    <Suspense>
      <OrganizationsScreen />
    </Suspense>
  );
}
