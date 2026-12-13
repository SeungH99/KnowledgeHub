"use client";

import { useEffect, useState } from "react";
import { frameDocument } from "@/components/viewer/cited-frame";
import { editorCopy } from "./copy";
import { renderPreview } from "./preview";

const DEBOUNCE_MS = 150;

/**
 * 미리보기(DR39, 확장 D47): 정화한 HTML을 스크립트 없는 샌드박스 iframe(srcdoc)에 담는다(열람 화면 뷰어와 같은 틀). 입력 150ms 뒤에 다시 그린다.
 * 머리에 "보여 줄 때 안전하지 않은 요소는 빠집니다" 한 줄. 저장본은 정화하지 않은 원문 그대로다.
 */
export function PreviewFrame({ format, text }: { format: string; text: string }) {
  const [html, setHtml] = useState(() => frameDocument(renderPreview(format, text)));
  useEffect(() => {
    const timer = setTimeout(() => setHtml(frameDocument(renderPreview(format, text))), DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [format, text]);
  return <iframe title={editorCopy.previewLabel} sandbox="allow-same-origin" srcDoc={html} className="block h-full min-h-60 w-full rounded-lg border border-border bg-white" />;
}
