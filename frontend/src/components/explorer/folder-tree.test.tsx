import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import type { FolderItem } from "@/lib/api/library";
import { emptyStore, folderStoreReducer, visibleRows, type FolderStore } from "./folder-store";
import { FolderTree, type FolderTreeProps } from "./folder-tree";

const f = (id: string, parent: string | null, name: string, has = false): FolderItem => ({ id, parent_id: parent, name, has_children: has });

function store(): FolderStore {
  let s = folderStoreReducer(emptyStore, { type: "rootLoaded", folders: [f("root", null, "새봄유통", true)] });
  s = folderStoreReducer(s, { type: "childrenLoaded", parentId: "root", folders: [f("a", "root", "가 규정", true), f("b", "root", "나 규정"), f("c", "root", "다 양식")] });
  s = folderStoreReducer(s, { type: "childrenLoaded", parentId: "a", folders: [f("a1", "a", "가-1"), f("a2", "a", "가-2")] });
  return s;
}

type Harness = Partial<FolderTreeProps> & { initialExpanded?: string[]; data?: FolderStore };

function Harness({ initialExpanded = ["root"], data = store(), onToggle, onSelect, ...rest }: Harness) {
  const [expanded, setExpanded] = useState(new Set(initialExpanded));
  const [selected, setSelected] = useState<string | null>("root");
  return (
    <FolderTree
      label="폴더"
      rows={visibleRows(data, expanded)}
      selectedId={selected}
      expanded={expanded}
      onToggle={(id, open) => {
        onToggle?.(id, open);
        setExpanded((previous) => {
          const next = new Set(previous);
          if (open) next.add(id);
          else next.delete(id);
          return next;
        });
      }}
      onSelect={(id) => {
        onSelect?.(id);
        setSelected(id);
      }}
      onRetry={() => undefined}
      {...rest}
    />
  );
}

const item = (name: string) => screen.getByRole("treeitem", { name });

describe("FolderTree ARIA structure (DR48)", () => {
  it("is a named tree whose items carry level, set size, position and expanded state, grouped by parent", () => {
    render(<Harness initialExpanded={["root", "a"]} />);
    const tree = screen.getByRole("tree", { name: "폴더" });
    expect(tree).toBeTruthy();
    const root = item("새봄유통");
    expect(root.getAttribute("aria-level")).toBe("1");
    expect(root.getAttribute("aria-setsize")).toBe("1");
    expect(root.getAttribute("aria-posinset")).toBe("1");
    expect(root.getAttribute("aria-expanded")).toBe("true");
    expect(item("나 규정").getAttribute("aria-posinset")).toBe("2");
    expect(item("나 규정").getAttribute("aria-setsize")).toBe("3");
    expect(item("나 규정").hasAttribute("aria-expanded")).toBe(false);
    expect(item("가-2").getAttribute("aria-level")).toBe("3");
    expect(item("가 규정").getAttribute("aria-expanded")).toBe("true");
    expect(within(root).getAllByRole("group")).toHaveLength(2);
    expect(within(item("가 규정")).getByRole("group").contains(item("가-1"))).toBe(true);
  });

  it("marks exactly one item as selected, the current folder", () => {
    render(<Harness />);
    expect(screen.getAllByRole("treeitem", { selected: true })).toHaveLength(1);
    expect(item("새봄유통").getAttribute("aria-selected")).toBe("true");
    expect(item("가 규정").getAttribute("aria-selected")).toBe("false");
    expect(tree().hasAttribute("aria-multiselectable")).toBe(false);
  });
});

const tree = () => screen.getByRole("tree");

describe("FolderTree keyboard (APG treeview, DR48)", () => {
  it("is one Tab stop: only the focused item has tabindex 0 and Tab lands on the selected one", async () => {
    const user = userEvent.setup();
    render(
      <>
        <button>앞</button>
        <Harness />
        <button>뒤</button>
      </>,
    );
    const zero = screen.getAllByRole("treeitem").filter((node) => node.getAttribute("tabindex") === "0");
    expect(zero).toEqual([item("새봄유통")]);
    await user.tab();
    await user.tab();
    expect(document.activeElement).toBe(item("새봄유통"));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "뒤" }));
  });

  it("moves with up and down and moves the tab stop with the focus", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    item("새봄유통").focus();
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(item("가 규정"));
    expect(item("가 규정").getAttribute("tabindex")).toBe("0");
    expect(item("새봄유통").getAttribute("tabindex")).toBe("-1");
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowDown}");
    expect(document.activeElement).toBe(item("다 양식"));
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(item("나 규정"));
  });

  it("expands a closed folder on right, then moves to its first child; left closes it, then moves to the parent", async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    render(<Harness onToggle={onToggle} />);
    item("가 규정").focus();
    await user.keyboard("{ArrowRight}");
    expect(onToggle).toHaveBeenCalledWith("a", true);
    expect(document.activeElement).toBe(item("가 규정"));
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(item("가-1"));
    await user.keyboard("{ArrowLeft}");
    expect(document.activeElement).toBe(item("가 규정"));
    await user.keyboard("{ArrowLeft}");
    expect(onToggle).toHaveBeenLastCalledWith("a", false);
    expect(document.activeElement).toBe(item("가 규정"));
    await user.keyboard("{ArrowLeft}");
    expect(document.activeElement).toBe(item("새봄유통"));
  });

  it("does nothing on right for a folder without children", async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    render(<Harness onToggle={onToggle} />);
    item("나 규정").focus();
    await user.keyboard("{ArrowRight}");
    expect(onToggle).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(item("나 규정"));
  });

  it("jumps with Home and End over the visible items", async () => {
    const user = userEvent.setup();
    render(<Harness initialExpanded={["root", "a"]} />);
    item("나 규정").focus();
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(item("다 양식"));
    await user.keyboard("{Home}");
    expect(document.activeElement).toBe(item("새봄유통"));
  });

  it("finds an item by typing the start of its name, repeated letters cycle, and the buffer clears after a pause", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    item("새봄유통").focus();
    await user.keyboard("다");
    expect(document.activeElement).toBe(item("다 양식"));
    await new Promise((resolve) => setTimeout(resolve, 750));
    await user.keyboard("가");
    expect(document.activeElement).toBe(item("가 규정"));
  });

  it("opens the folder on Enter and on Space while the focus stays on the tree item", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} />);
    item("나 규정").focus();
    await user.keyboard("{Enter}");
    expect(onSelect).toHaveBeenLastCalledWith("b");
    expect(document.activeElement).toBe(item("나 규정"));
    expect(item("나 규정").getAttribute("aria-selected")).toBe("true");
    expect(item("새봄유통").getAttribute("aria-selected")).toBe("false");
    item("다 양식").focus();
    await user.keyboard(" ");
    expect(onSelect).toHaveBeenLastCalledWith("c");
  });

  it("selects on click and focuses the clicked item", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} />);
    await user.click(screen.getByText("나 규정"));
    expect(onSelect).toHaveBeenCalledWith("b");
    expect(document.activeElement).toBe(item("나 규정"));
  });

  it("toggles a folder when its chevron is clicked without selecting it", async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    const onSelect = vi.fn();
    render(<Harness onToggle={onToggle} onSelect={onSelect} />);
    await user.click(within(item("가 규정")).getAllByTestId("tree-chevron")[0]);
    expect(onToggle).toHaveBeenCalledWith("a", true);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("has no Delete or Backspace shortcut and no single-letter command keys", async () => {
    const user = userEvent.setup();
    const onMenuSelect = vi.fn();
    const onSelect = vi.fn();
    render(<Harness onMenuSelect={onMenuSelect} onSelect={onSelect} menuItems={() => [{ id: "remove", label: "지우기" }]} />);
    item("나 규정").focus();
    await user.keyboard("{Delete}{Backspace}");
    expect(onMenuSelect).not.toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(onSelect).not.toHaveBeenCalled();
  });
});

describe("FolderTree motion (DR50)", () => {
  it("rotates only the chevron, 150ms ease-out, and only when motion is allowed; the tree itself has no height animation", () => {
    render(<Harness initialExpanded={["root", "a"]} />);
    const chevron = within(item("가 규정")).getAllByTestId("tree-chevron")[0].querySelector("svg") as SVGElement;
    expect(chevron.getAttribute("class")).toContain("motion-safe:duration-150");
    expect(chevron.getAttribute("class")).toContain("motion-safe:ease-ui-out");
    expect(chevron.getAttribute("class")).toContain("rotate-90");
    expect(within(tree()).getAllByRole("group").every((group) => !/transition|animate/.test(group.getAttribute("class") ?? ""))).toBe(true);
  });
});

describe("FolderTree rename and row menu (DR48)", () => {
  it("asks for a rename on F2 only where renaming is allowed", async () => {
    const user = userEvent.setup();
    const onRenameRequest = vi.fn();
    render(<Harness onRenameRequest={onRenameRequest} canRename={(id) => id !== "root"} />);
    item("새봄유통").focus();
    await user.keyboard("{F2}");
    expect(onRenameRequest).not.toHaveBeenCalled();
    item("나 규정").focus();
    await user.keyboard("{F2}");
    expect(onRenameRequest).toHaveBeenCalledWith("b");
  });

  const menuItems = (id: string) => (id === "root" ? [{ id: "ask", label: "이 폴더에 질문" }] : [{ id: "rename", label: "이름 바꾸기" }, { id: "remove", label: "지우기", danger: true }]);

  it("opens the row menu with Shift+F10 or the menu key, moves inside it, and returns the focus to the item on Escape", async () => {
    const user = userEvent.setup();
    render(<Harness menuItems={menuItems} onMenuSelect={() => undefined} />);
    item("나 규정").focus();
    await user.keyboard("{Shift>}{F10}{/Shift}");
    const menu = screen.getByRole("menu", { name: "나 규정 작업" });
    expect(within(menu).getAllByRole("menuitem").map((entry) => entry.textContent)).toEqual(["이름 바꾸기", "지우기"]);
    expect(document.activeElement).toBe(within(menu).getByRole("menuitem", { name: "이름 바꾸기" }));
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(within(menu).getByRole("menuitem", { name: "지우기" }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(item("나 규정"));
    await user.keyboard("{ContextMenu}");
    expect(screen.getByRole("menu")).toBeTruthy();
  });

  it("reports the chosen menu item, closes the menu and leaves the focus decision to the caller", async () => {
    const user = userEvent.setup();
    const onMenuSelect = vi.fn();
    render(<Harness menuItems={menuItems} onMenuSelect={onMenuSelect} />);
    item("나 규정").focus();
    await user.keyboard("{ContextMenu}");
    await user.keyboard("{ArrowDown}{Enter}");
    expect(onMenuSelect).toHaveBeenCalledWith("b", "remove");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("opens no menu for an item without actions", async () => {
    const user = userEvent.setup();
    render(<Harness menuItems={() => []} onMenuSelect={() => undefined} />);
    item("나 규정").focus();
    await user.keyboard("{ContextMenu}");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("opens the menu on right click", async () => {
    const user = userEvent.setup();
    render(<Harness menuItems={menuItems} onMenuSelect={() => undefined} />);
    await user.pointer({ keys: "[MouseRight]", target: screen.getByText("나 규정") });
    expect(screen.getByRole("menu", { name: "나 규정 작업" })).toBeTruthy();
  });
});

describe("FolderTree states", () => {
  it("shows a hidden skeleton row while children load and a retry item that retries on Enter", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    let data = folderStoreReducer(store(), { type: "childrenLoading", parentId: "a" });
    const { rerender } = render(<Harness initialExpanded={["root", "a"]} data={data} onRetry={onRetry} />);
    expect(screen.getByTestId("tree-skeleton").getAttribute("aria-hidden")).toBe("true");
    data = folderStoreReducer(data, { type: "childrenFailed", parentId: "a" });
    rerender(<Harness initialExpanded={["root", "a"]} data={data} onRetry={onRetry} />);
    const retry = screen.getByRole("treeitem", { name: /폴더를 불러오지 못했습니다/ });
    retry.focus();
    await user.keyboard("{Enter}");
    expect(onRetry).toHaveBeenCalledWith("a");
  });

  it("disables items with a visible reason and does not select them", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} disabledReason={(id) => (id === "b" ? "지금 있는 폴더입니다." : undefined)} />);
    const disabled = item("나 규정");
    expect(disabled.getAttribute("aria-disabled")).toBe("true");
    expect(document.getElementById(disabled.getAttribute("aria-describedby") as string)?.textContent).toBe("지금 있는 폴더입니다.");
    expect(screen.getByText("지금 있는 폴더입니다.")).toBeTruthy();
    disabled.focus();
    await user.keyboard("{Enter}");
    await user.click(disabled);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("moves the focus when asked to (after a confirmed action)", () => {
    const { rerender } = render(<Harness focusRequest={null} />);
    rerender(<Harness focusRequest={{ id: "c", nonce: 1 }} />);
    expect(document.activeElement).toBe(item("다 양식"));
  });

  it("renders a custom label for the item being renamed and ignores tree keys typed into it", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<Harness onSelect={onSelect} renamingId="b" renderRename={(row) => <input aria-label={`${row.name} 이름 바꾸기`} defaultValue={row.name} />} />);
    const input = screen.getByRole("textbox", { name: "나 규정 이름 바꾸기" });
    await user.click(input);
    await user.keyboard("{Home}{ArrowLeft}x{Enter}");
    expect(onSelect).not.toHaveBeenCalled();
  });
});

describe("FolderTree type-ahead with a Korean IME (review 8)", () => {
  // IME가 켜진 채 트리(편집할 수 없는 요소)에서 누르면 브라우저는 key "Process"와 물리 키(code)만 준다.
  const press = (code: string, shift = false) => {
    const target = document.activeElement as HTMLElement;
    target.dispatchEvent(new KeyboardEvent("keydown", { key: "Process", code, shiftKey: shift, bubbles: true, cancelable: true, isComposing: true }));
  };

  it("jumps to the folder whose name starts with the typed syllable, ㄱ then ㅜ for 구", async () => {
    render(<Harness initialExpanded={["root"]} data={folderStoreReducer(store(), { type: "created", folder: f("g", "root", "구매 규정") })} />);
    item("새봄유통").focus();
    press("KeyR");
    expect(document.activeElement).toBe(item("가 규정"));
    press("KeyN");
    expect(document.activeElement).toBe(item("구매 규정"));
  });

  it("still finds a folder when a whole syllable arrives as one character", async () => {
    const user = userEvent.setup();
    render(<Harness initialExpanded={["root"]} data={folderStoreReducer(store(), { type: "created", folder: f("g", "root", "구매 규정") })} />);
    item("새봄유통").focus();
    await user.keyboard("구");
    expect(document.activeElement).toBe(item("구매 규정"));
  });
});
