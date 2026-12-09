import { Library } from "lucide-react";

export default function Home() {
  return (
    <main className="mx-auto flex min-h-screen max-w-answer-max flex-col justify-center gap-space-base px-space-xl py-space-2xl">
      <Library aria-hidden="true" className="size-8 text-primary" />
      <h1 className="font-head text-display text-text">KnowledgeHub AI</h1>
      <p className="text-body text-text-secondary">내가 볼 수 있는 사내 규정에 근거해 답합니다</p>
    </main>
  );
}
