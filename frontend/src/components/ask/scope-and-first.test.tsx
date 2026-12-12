import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { FirstScreen } from "./first-screen";
import { ScopeChip } from "./scope-chip";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...props}>{children}</a>
  ),
}));

describe("ScopeChip (DR42, 세부 확정 3)", () => {
  it("says 범위: 볼 수 있는 모든 문서 and has no clear button when there is no scope", () => {
    render(<ScopeChip scope={null} onOpenPicker={() => undefined} onClear={() => undefined} />);

    expect(screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "범위 지우기" })).toBeNull();
  });

  it("shows 범위: {폴더} with a × named 범위 지우기", async () => {
    const onClear = vi.fn();
    render(<ScopeChip scope={{ folderId: "f1", name: "구매 규정" }} onOpenPicker={() => undefined} onClear={onClear} />);

    expect(screen.getByRole("button", { name: "범위: 구매 규정" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "범위 지우기" }));
    expect(onClear).toHaveBeenCalledTimes(1);
  });

  it("opens the folder picker when the chip is pressed", async () => {
    const onOpenPicker = vi.fn();
    render(<ScopeChip scope={null} onOpenPicker={onOpenPicker} onClear={() => undefined} />);

    await userEvent.click(screen.getByRole("button", { name: "범위: 볼 수 있는 모든 문서" }));

    expect(onOpenPicker).toHaveBeenCalledTimes(1);
  });

  it("is 44px high and rounded.md, not a pill", () => {
    render(<ScopeChip scope={{ folderId: "f1", name: "구매 규정" }} onOpenPicker={() => undefined} onClear={() => undefined} />);

    const chip = screen.getByRole("button", { name: "범위: 구매 규정" });
    const frame = chip.parentElement!;
    expect(frame.className).toContain("min-h-touch-target");
    expect(frame.className).toContain("rounded-md");
    expect(frame.className).not.toContain("rounded-full");
    expect(screen.getByRole("button", { name: "범위 지우기" }).className).toContain("w-touch-target");
  });
});

const seeds = [1, 2, 3, 4, 5].map((n) => ({ id: `s${n}`, text: `예시 질문 ${n}` }));
const folders = [
  { id: "f1", parent_id: "root", name: "구매 규정", has_children: false },
  { id: "f2", parent_id: "root", name: "경비", has_children: false },
];
const base = { orgId: "o1", isAdmin: false, seeds, folders, noDocuments: false, seedsFailed: false, onSeed: () => undefined, onFolder: () => undefined };

describe("FirstScreen (DR7, DR35)", () => {
  it("has the one-line intro as the focusable h1", () => {
    render(<FirstScreen {...base} />);

    const heading = screen.getByRole("heading", { level: 1, name: "내가 볼 수 있는 사내 규정에 근거해 답합니다" });
    expect(heading.getAttribute("tabindex")).toBe("-1");
  });

  it("lists at most four example questions and puts the clicked one into the composer without sending", async () => {
    const onSeed = vi.fn();
    render(<FirstScreen {...base} onSeed={onSeed} />);

    const group = screen.getByRole("group", { name: "예시 질문" });
    expect(within(group).getAllByRole("button")).toHaveLength(4);
    await userEvent.click(within(group).getByRole("button", { name: "예시 질문 2" }));
    expect(onSeed).toHaveBeenCalledWith(seeds[1]);
  });

  it("labels the visible top-level folders 볼 수 있는 폴더 and only fills the scope when one is pressed", async () => {
    const onFolder = vi.fn();
    render(<FirstScreen {...base} onFolder={onFolder} />);

    const group = screen.getByRole("group", { name: "볼 수 있는 폴더" });
    expect(within(group).getAllByRole("button").map((button) => button.textContent)).toEqual(["구매 규정", "경비"]);
    await userEvent.click(within(group).getByRole("button", { name: "경비" }));
    expect(onFolder).toHaveBeenCalledWith(folders[1]);
  });

  it("makes folder chips 44px high with rounded.md", () => {
    render(<FirstScreen {...base} />);

    const chip = screen.getByRole("button", { name: "구매 규정" });
    expect(chip.className).toContain("min-h-touch-target");
    expect(chip.className).toContain("rounded-md");
  });

  it("zero visible documents: says so, hides the examples and folder chips, and offers no link to a member", () => {
    render(<FirstScreen {...base} noDocuments />);

    expect(screen.getByText("아직 볼 수 있는 문서가 없습니다.")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "예시 질문" })).toBeNull();
    expect(screen.queryByRole("group", { name: "볼 수 있는 폴더" })).toBeNull();
    expect(screen.queryByRole("link", { name: "문서 관리" })).toBeNull();
  });

  it("zero visible documents: only an ADMIN gets the 문서 관리 link", () => {
    render(<FirstScreen {...base} noDocuments isAdmin />);

    expect(screen.getByRole("link", { name: "문서 관리" }).getAttribute("href")).toBe("/o/o1/documents");
  });

  it("leaves out the empty group labels while the lists are still loading", () => {
    render(<FirstScreen {...base} seeds={null} folders={null} />);

    expect(screen.queryByRole("group", { name: "예시 질문" })).toBeNull();
    expect(screen.queryByRole("group", { name: "볼 수 있는 폴더" })).toBeNull();
  });

  it("tells that the examples could not be loaded and keeps the rest usable", () => {
    render(<FirstScreen {...base} seeds={null} seedsFailed />);

    expect(screen.getByText("예시 질문을 불러오지 못했습니다.")).toBeTruthy();
  });
});
