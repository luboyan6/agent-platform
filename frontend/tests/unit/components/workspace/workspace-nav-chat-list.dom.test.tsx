import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { cleanup, render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";

import { WorkspaceNavChatList } from "@/components/workspace/workspace-nav-chat-list";
import { useAuth } from "@/core/auth/AuthProvider";
import { enUS } from "@/core/i18n/locales/en-US";

rs.mock("next/navigation", () => ({
  usePathname: () => "/workspace/chats",
}));
rs.mock("next/link", () => ({
  default: ({ children, ...props }: ComponentProps<"a">) => (
    <a {...props}>{children}</a>
  ),
}));
rs.mock("@/components/ui/sidebar", () => ({
  SidebarGroup: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SidebarMenu: ({ children }: { children: React.ReactNode }) => (
    <ul>{children}</ul>
  ),
  SidebarMenuItem: ({ children }: { children: React.ReactNode }) => (
    <li>{children}</li>
  ),
  SidebarMenuButton: ({
    children,
    asChild,
    isActive: _isActive,
    tooltip: _tooltip,
    ...props
  }: ComponentProps<"button"> & {
    asChild?: boolean;
    isActive?: boolean;
    tooltip?: unknown;
  }) =>
    asChild ? (
      <>{children}</>
    ) : (
      <button type="button" {...props}>
        {children}
      </button>
    ),
  useSidebar: () => ({ setOpenMobile: rs.fn() }),
}));
rs.mock("@/core/agents", () => ({
  useAgentsApiEnabled: () => ({ enabled: true }),
}));
rs.mock("@/core/auth/AuthProvider", () => ({ useAuth: rs.fn() }));
rs.mock("@/core/i18n/hooks", () => ({ useI18n: () => ({ t: enUS }) }));
rs.mock("@/core/static-mode", () => ({ isStaticWebsiteOnly: () => false }));

afterEach(() => {
  cleanup();
  rs.clearAllMocks();
});

function renderWithRole(role: "admin" | "user" | null) {
  rs.mocked(useAuth).mockReturnValue({
    user: role
      ? { id: "u-1", system_role: role, permissions: undefined }
      : null,
  } as ReturnType<typeof useAuth>);
  render(<WorkspaceNavChatList />);
}

describe("WorkspaceNavChatList capability center gating", () => {
  it("shows the Capability Center link to admins", () => {
    renderWithRole("admin");
    const link = screen.getByRole("link", { name: enUS.capabilities.title });
    expect(link.getAttribute("href")).toBe("/workspace/capabilities");
  });

  it("hides the Capability Center link from regular users", () => {
    renderWithRole("user");
    expect(
      screen.queryByRole("link", { name: enUS.capabilities.title }),
    ).toBeNull();
    // Other navigation entries remain available.
    expect(screen.getByRole("link", { name: enUS.sidebar.chats })).toBeTruthy();
  });

  it("hides the Capability Center link when signed out", () => {
    renderWithRole(null);
    expect(
      screen.queryByRole("link", { name: enUS.capabilities.title }),
    ).toBeNull();
  });
});

describe("WorkspaceNavChatList agents menu gating", () => {
  it("shows the agents link to admins", () => {
    renderWithRole("admin");
    const link = screen.getByRole("link", { name: enUS.sidebar.agents });
    expect(link.getAttribute("href")).toBe("/workspace/agents");
  });

  it("hides the agents link from regular users", () => {
    renderWithRole("user");
    expect(
      screen.queryByRole("link", { name: enUS.sidebar.agents }),
    ).toBeNull();
    expect(screen.getByRole("link", { name: enUS.sidebar.chats })).toBeTruthy();
  });

  it("hides the agents link when signed out", () => {
    renderWithRole(null);
    expect(
      screen.queryByRole("link", { name: enUS.sidebar.agents }),
    ).toBeNull();
  });
});

describe("WorkspaceNavChatList scheduled tasks menu gating", () => {
  it("shows the scheduled tasks link to admins", () => {
    renderWithRole("admin");
    const link = screen.getByRole("link", {
      name: enUS.sidebar.scheduledTasks,
    });
    expect(link.getAttribute("href")).toBe("/workspace/scheduled-tasks");
  });

  it("hides the scheduled tasks link from regular users", () => {
    renderWithRole("user");
    expect(
      screen.queryByRole("link", { name: enUS.sidebar.scheduledTasks }),
    ).toBeNull();
    expect(screen.getByRole("link", { name: enUS.sidebar.chats })).toBeTruthy();
  });

  it("hides the scheduled tasks link when signed out", () => {
    renderWithRole(null);
    expect(
      screen.queryByRole("link", { name: enUS.sidebar.scheduledTasks }),
    ).toBeNull();
  });
});
