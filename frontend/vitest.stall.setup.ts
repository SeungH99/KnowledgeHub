// 탐지 실행(npm run test:stall)에서만 불러오는 setup. 0ms 타이머를 건 직후 3ms 동안 CPU를 쓴다.
//
// 흉내 내는 것: 프로세스가 CPU를 잠깐 잃어(부하가 큰 PC, CI 러너) 0ms 타이머가 이미 만료된 채로 다음 작업을 맞는 순서.
// 그러면 타이머가 React 스케줄러의 다음 작업(useEffect를 돌리는 setImmediate)보다 먼저 돈다.
// Testing Library의 findBy*와 waitFor는 요소가 DOM에 나오면 0ms 타이머 하나를 기다리고 끝나므로, 시험이 effect의 결과
// (포커스 이동, 타이머 등록)를 읽는 줄보다 effect가 늦게 도는 일이 생긴다.
//
// 정당한 순서인 이유: 0ms 타이머와 setImmediate 사이에는 실행 순서 보장이 없다. 평소에 effect가 먼저 도는 것은 우연한
// 시간 차이일 뿐이어서, 이 순서에서 깨지는 시험은 부하 없는 실행에서도 가끔 깨진다.
//
// 한계: vi.useFakeTimers로 setTimeout까지 가짜로 바꾼 시험에서는 이 지연이 걸리지 않는다(가짜 타이머가 전역 setTimeout을
// 바꿔 놓는 동안에는 아래 래퍼를 거치지 않는다). 그런 시험은 이 실행으로 확인되지 않는다.
const realSetTimeout = globalThis.setTimeout;

function burn(ms: number) {
  const end = performance.now() + ms;
  while (performance.now() < end) {
    // 의도적인 busy wait
  }
}

globalThis.setTimeout = ((fn: (...args: unknown[]) => void, ms?: number, ...rest: unknown[]) => {
  const id = realSetTimeout(fn, ms, ...rest);
  if (ms === 0 || ms === undefined) burn(3);
  return id;
}) as typeof setTimeout;
