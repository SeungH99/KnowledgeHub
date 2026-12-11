/** 사용자가 동작 줄이기를 켰는가. 켜져 있으면 퇴장 애니메이션을 기다리지 않고 바로 치운다(DR23 "모든 전환 즉시"). */
export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
