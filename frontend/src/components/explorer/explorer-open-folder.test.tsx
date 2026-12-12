import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Organization, Session } from "@/lib/api/auth";
import { OrgContext } from "@/components/app-shell/org-shell";
import { ExplorerScreen } from "./explorer-screen";
import { FakeServer, ORG, seededServer } from "./test-support";
import { ExplorerProvider } from "./use-explorer";

const replace = vi.fn();
let query = "";
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace }), usePathname: () => `/o/${ORG}/documents`, useSearchParams: () => new URLSearchParams(query) }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: { href: string; children: React.ReactNode }) => <a href={href} {...props}>{children}</a> }));

let server: FakeServer;

beforeEach(() => {
  replace.mockReset();
  sessionStorage.clear();
  server = seededServer();
  vi.stubGlobal("matchMedia", (media: string) => ({ media, matches: true, addEventListener() {}, removeEventListener() {} }));
});
afterEach(() => vi.unstubAllGlobals());

function mount(strict = false, install = true) {
  if (install) server.install();
  const org: Organization = { id: ORG, name: "새봄유통", role: "ADMIN", admin_scope: "ORG_ALL" };
  const session: Session = { user_id: "7", user: { display_name: "김서연" }, organizations: [org] };
  const tree = (
    <OrgContext.Provider value={{ org, session }}>
      <ExplorerProvider>
        <ExplorerScreen />
      </ExplorerProvider>
    </OrgContext.Provider>
  );
  return render(strict ? <StrictMode>{tree}</StrictMode> : tree);
}

describe("opening a folder from the address (?folder=, used by the detail screen's back link)", () => {
  it("opens that folder with its parents expanded in the tree, and then drops the parameter from the address", async () => {
    query = "folder=approval";
    mount();

    const title = await screen.findByRole("heading", { level: 1, name: "승인 절차" });
    await waitFor(() => expect(document.activeElement).toBe(title));
    const tree = await screen.findByRole("treeitem", { name: "승인 절차" });
    expect(tree.getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("treeitem", { name: "구매 규정" }).getAttribute("aria-expanded")).toBe("true");
    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/o/${ORG}/documents`));
  });

  it("falls back to the root folder and still drops the parameter when the folder is not in the tree", async () => {
    query = "folder=gone";
    mount();
    await screen.findByRole("heading", { level: 1, name: "새봄유통" });
    await waitFor(() => expect(replace).toHaveBeenCalledWith(`/o/${ORG}/documents`));
  });

  it("drops the parameter only once the lookup really finished: an effect cleanup (StrictMode) must not count as finished", async () => {
    query = "folder=approval";
    mount(true);

    await screen.findByRole("heading", { level: 1, name: "승인 절차" });
    await waitFor(() => expect(replace).toHaveBeenCalled());
    expect(replace).toHaveBeenCalledTimes(1);
  });

  it("does not drop the parameter when the lookup was cancelled (the screen went away mid-lookup)", async () => {
    query = "folder=approval";
    server.hold("GET", "parent_id=root");
    const view = mount();
    await screen.findByRole("treeitem", { name: "새봄유통" });

    view.unmount();
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(replace).not.toHaveBeenCalled();
  });

  it("opens a folder whose parents it has just read (answered from memory) with the parents expanded in a tree that has their children", async () => {
    query = "";
    const first = mount();
    (await screen.findByRole("treeitem", { name: "구매 규정" })).focus();
    await userEvent.keyboard("{ArrowRight}");
    await screen.findByRole("treeitem", { name: "승인 절차" });
    first.unmount();

    query = "folder=approval";
    mount(false, false);

    await screen.findByRole("heading", { level: 1, name: "승인 절차" });
    expect((await screen.findByRole("treeitem", { name: "승인 절차" })).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("treeitem", { name: "구매 규정" }).getAttribute("aria-expanded")).toBe("true");
  });
});
