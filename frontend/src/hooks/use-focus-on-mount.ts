"use client";

import { useEffect, useRef } from "react";

/** 화면이 열리면 제목(tabindex -1)으로 포커스를 옮긴다(화면정의서 KH-S02 포커스, DR23 숨김 h1). */
export function useFocusOnMount<T extends HTMLElement>(enabled = true) {
  const ref = useRef<T>(null);
  useEffect(() => {
    if (enabled) ref.current?.focus();
  }, [enabled]);
  return ref;
}
