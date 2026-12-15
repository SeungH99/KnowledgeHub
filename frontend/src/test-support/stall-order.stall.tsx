import { render, screen, waitFor } from "@testing-library/react";
import { useEffect, useRef, useState } from "react";
import { describe, expect, it } from "vitest";

// npm run test:stall에서만 도는 시험이다(파일 이름이 *.stall.tsx라 npm test에는 들어가지 않는다).
// 탐지 실행(vitest.stall.setup.ts)이 정말로 "요소는 DOM에 있는데 effect는 아직 안 돈" 순서를 만드는지 본다.
// React나 Testing Library가 바뀌어 이 순서가 더 생기지 않으면 이 시험이 실패한다. 그때는 탐지 실행이 아무것도 잡지 못한다는 뜻이다.
function LateFocus() {
  const [ready, setReady] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    void Promise.resolve().then(() => setReady(true));
  }, []);
  useEffect(() => {
    if (ready) title.current?.focus();
  });
  return ready ? (
    <h1 ref={title} tabIndex={-1}>
      title
    </h1>
  ) : (
    <p>loading</p>
  );
}

describe("the stall run", () => {
  it("lets findBy return before the effect moves the focus, and waitFor on the condition sees the focus", async () => {
    // 이 순서는 시간에 기대지 않는다(commit 뒤 스케줄러는 항상 양보하고, 3ms를 태운 0ms 타이머는 다음 순환에서 먼저 돈다). 반복을 늘려도 더 강해지지 않아 5번으로 둔다.
    const runs = 5;
    let focusedRightAfterFind = 0;
    for (let run = 0; run < runs; run += 1) {
      const view = render(<LateFocus />);
      const title = await screen.findByRole("heading", { level: 1 });
      if (document.activeElement === title) focusedRightAfterFind += 1;
      await waitFor(() => expect(document.activeElement).toBe(title));
      view.unmount();
    }
    expect(focusedRightAfterFind).toBe(0);
  });
});
