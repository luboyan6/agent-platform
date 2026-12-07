import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { cleanup, render, screen } from "@testing-library/react";

import { SidebarProvider } from "@/components/ui/sidebar";
import { WorkspaceNavChatList } from "@/components/workspace/workspace-nav-chat-list";

const auth = rs.hoisted(() => ({ role: "admin" as string | null }));
rs.mock("@/core/auth/AuthProvider", () => ({
  useAuth: () => ({ user: auth.role ? { system_role: auth.role } : null }),
}));
rs.mock("@/core/agents", () => ({
  useAgentsApiEnabled: () => ({ enabled: true }),
}));
rs.mock("@/core/auth/permissions", () => ({
  hasPermission: () => false,
  PERMISSIONS: { RUNS_READ: "runs:read" },
}));
rs.mock("@/core/static-mode", () => ({ isStaticWebsiteOnly: () => false }));
rs.mock("next/navigation", () => ({ usePathname: () => "/workspace/chats" }));
rs.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({
    t: {
      workspaceSearch: { open: "Search", title: "Search" },
      sidebar: {
        chats: "Chats",
        agents: "Agents",
        scheduledTasks: "Scheduled tasks",
      },
      capabilities: { title: "Capability Center" },
      usage: { title: "Usage" },
    },
  }),
}));

afterEach(cleanup);

describe("workspace capability navigation", () => {
  it.each([
    ["admin", true],
    ["finance", false],
    ["user", false],
    [null, false],
  ])("shows the menu for role %s: %s", (role, visible) => {
    auth.role = role;
    render(
      <SidebarProvider>
        <WorkspaceNavChatList />
      </SidebarProvider>,
    );
    expect(
      screen.queryByRole("link", { name: "Capability Center" }) !== null,
    ).toBe(visible);
  });
});
