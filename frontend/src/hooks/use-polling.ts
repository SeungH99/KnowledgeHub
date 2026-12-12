import { useEffect, useRef } from "react";

/** 자동 갱신 간격(DR12, DR43): 트레이, 목록, 상세 모두 5초. */
export const POLL_MS = 5000;

/**
 * 켜져 있는 동안 5초마다 callback을 부른다. 탭이 가려지면 멈추고 다시 보이면 바로 한 번 읽는다(DR43).
 * 앞의 읽기가 끝나지 않았으면 겹쳐 부르지 않는다.
 */
export function usePolling(callback: () => void | Promise<unknown>, enabled: boolean): void {
  const latest = useRef(callback);
  latest.current = callback;

  useEffect(() => {
    if (!enabled) return;
    let busy = false;
    let timer: ReturnType<typeof setInterval> | null = null;

    function tick() {
      if (busy) return;
      const result = latest.current();
      if (result && typeof (result as Promise<unknown>).then === "function") {
        busy = true;
        const release = () => {
          busy = false;
        };
        (result as Promise<unknown>).then(release, release);
      }
    }
    function start() {
      if (timer === null) timer = setInterval(tick, POLL_MS);
    }
    function stop() {
      if (timer !== null) clearInterval(timer);
      timer = null;
    }
    function onVisibility() {
      if (document.visibilityState === "visible") {
        tick();
        start();
      } else stop();
    }

    if (document.visibilityState === "visible") start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [enabled]);
}
