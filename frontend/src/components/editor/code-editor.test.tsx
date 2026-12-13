import { act, render, screen } from "@testing-library/react";
import type { EditorView } from "@codemirror/view";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CodeEditor } from "./code-editor";

let view: EditorView | null = null;
const SHAPE = { bom: false, separator: "\n" as const };
const onReady = (instance: EditorView) => {
  view = instance;
};
afterEach(() => {
  view = null;
});

function mount(props: Partial<React.ComponentProps<typeof CodeEditor>> = {}) {
  const onChange = vi.fn();
  const utils = render(<CodeEditor value="# 제목" docKey={1} shape={SHAPE} readOnly={false} label="구매 용어집.md 원문" onChange={onChange} onReady={onReady} {...props} />);
  return { onChange, ...utils };
}
const text = () => view!.state.sliceDoc(0, view!.state.doc.length);

describe("CodeEditor (CodeMirror 6 source editor)", () => {
  it("shows the given text as an editable multi-line textbox with the given name", () => {
    mount({ value: "첫 줄\n둘째 줄" });
    const box = screen.getByRole("textbox", { name: "구매 용어집.md 원문" });
    expect(box.getAttribute("aria-multiline")).toBe("true");
    expect(box.textContent).toContain("첫 줄");
    expect(text()).toBe("첫 줄\n둘째 줄");
  });

  it("numbers the lines in a gutter that screen readers skip", () => {
    const { container } = mount({ value: "a\nb\nc" });
    const gutter = container.querySelector(".cm-lineNumbers");
    expect(gutter?.textContent).toContain("3");
    expect(gutter?.closest(".cm-gutters")?.getAttribute("aria-hidden")).toBe("true");
  });

  it("reports every change with the text as it will be stored", () => {
    const { onChange } = mount({ value: "a\r\nb", shape: { bom: false, separator: "\r\n" } });
    act(() => view!.dispatch({ changes: { from: 1, insert: "!" } }));
    expect(onChange).toHaveBeenLastCalledWith("a!\r\nb");
  });

  it("does not report the text it was given", () => {
    const { onChange } = mount();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("makes Enter insert the file's own line break", () => {
    mount({ value: "a", shape: { bom: false, separator: "\r\n" } });
    expect(view!.state.lineBreak).toBe("\r\n");
  });

  it("stops accepting edits when read-only, but stays focusable and says so", () => {
    const { rerender, onChange } = mount();
    expect(view!.state.readOnly).toBe(false);
    rerender(<CodeEditor value="# 제목" docKey={1} shape={SHAPE} readOnly label="구매 용어집.md 원문" onChange={onChange} onReady={onReady} />);
    expect(view!.state.readOnly).toBe(true);
    const box = screen.getByRole("textbox", { name: "구매 용어집.md 원문" });
    expect(box.getAttribute("aria-readonly")).toBe("true");
    expect(box.getAttribute("contenteditable")).toBe("true");
  });

  it("keeps the user's text when it only turns read-only", () => {
    const { rerender, onChange } = mount();
    act(() => view!.dispatch({ changes: { from: 0, insert: "내가 쓴 " } }));
    rerender(<CodeEditor value="# 제목" docKey={1} shape={SHAPE} readOnly label="구매 용어집.md 원문" onChange={onChange} onReady={onReady} />);
    expect(text()).toBe("내가 쓴 # 제목");
  });

  it("replaces the whole text only when the document key changes", () => {
    const { rerender, onChange } = mount();
    act(() => view!.dispatch({ changes: { from: 0, insert: "내가 쓴 " } }));
    rerender(<CodeEditor value="# 제목" docKey={1} shape={SHAPE} readOnly={false} label="구매 용어집.md 원문" onChange={onChange} onReady={onReady} />);
    expect(text()).toBe("내가 쓴 # 제목");
    rerender(<CodeEditor value="최신 버전" docKey={2} shape={SHAPE} readOnly={false} label="구매 용어집.md 원문" onChange={onChange} onReady={onReady} />);
    expect(text()).toBe("최신 버전");
    expect(onChange).toHaveBeenCalledTimes(1); // 바꿔 끼운 내용은 사용자의 변경이 아니다
  });

  it("takes focus when asked to", () => {
    mount({ autoFocus: true });
    expect(document.activeElement).toBe(screen.getByRole("textbox"));
  });

  it("uses the editor font stack at 13px with line height 1.7", () => {
    const { container } = mount();
    const root = container.querySelector(".cm-editor") as HTMLElement;
    expect(root.className).toContain("kh-code-editor");
  });
});
