import { useSyncExternalStore } from "react";
import { vi } from "vitest";

// next/navigation 흉내: 주소 스택(push, replace, back)과 구독. 열기·닫기·뒤로 가기가 주소로 이뤄지는 화면을 시험한다.
type Entry = { pathname: string; search: string };
let stack: Entry[] = [];
let index = 0;
const listeners = new Set<() => void>();
let snapshot: Entry = { pathname: "/", search: "" };

function parse(url: string): Entry {
  const [pathname, search = ""] = url.split("?");
  return { pathname, search };
}
function publish() {
  snapshot = { ...stack[index] };
  listeners.forEach((listener) => listener());
}

export const navHistory = {
  reset(url: string) {
    stack = [parse(url)];
    index = 0;
    publish();
  },
  get url() {
    const { pathname, search } = stack[index];
    return search ? `${pathname}?${search}` : pathname;
  },
  get length() {
    return stack.length;
  },
  /** 브라우저 뒤로 가기 단추. */
  back() {
    if (index > 0) index -= 1;
    publish();
  },
  push: vi.fn((url: string) => {
    stack = [...stack.slice(0, index + 1), parse(url)];
    index += 1;
    publish();
  }),
  replace: vi.fn((url: string) => {
    stack[index] = parse(url);
    publish();
  }),
};

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};
const read = () => snapshot;

export const navMock = {
  useRouter: () => ({ push: navHistory.push, replace: navHistory.replace, back: () => navHistory.back() }),
  usePathname: () => useSyncExternalStore(subscribe, read, read).pathname,
  useSearchParams: () => {
    const { search } = useSyncExternalStore(subscribe, read, read);
    return new URLSearchParams(search);
  },
};
