// "떠나기 전에 먼저 할 일" 등록처. 편집기는 저장되지 않은 변경이 있으면 이동 전에 임시 저장을 비우고 안 되면 "편집을 멈추고 나갈까요?"를 묻는다.
// 같은 출처 링크는 편집기가 클릭을 직접 가로채지만, 트리의 폴더 단추처럼 링크가 아닌 이동은 이 등록처를 거쳐야 같은 규칙을 지킨다.

/** 가드가 이동을 넘겨받으면 true(이동은 가드가 나중에 go로 한다), 할 말이 없으면 false(부른 쪽이 직접 간다). */
export type LeaveGuard = (href: string, go: () => void) => boolean;

let current: LeaveGuard | null = null;

/** 가드를 등록하고 해제 함수를 돌려준다. 해제는 자기가 등록한 가드일 때만 지운다. */
export function registerLeaveGuard(guard: LeaveGuard): () => void {
  current = guard;
  return () => {
    if (current === guard) current = null;
  };
}

export function runLeaveGuard(href: string, go: () => void): boolean {
  return current ? current(href, go) : false;
}
