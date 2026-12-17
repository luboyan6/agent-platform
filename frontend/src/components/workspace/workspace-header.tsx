"use client";

import { MessageSquarePlus } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar";
import { useI18n } from "@/core/i18n/hooks";
import { env } from "@/env";
import { cn } from "@/lib/utils";

import { useWorkspaceSidebarExpanded } from "./workspace-sidebar-frame";
import { WorkspaceSidebarTrigger } from "./workspace-sidebar-trigger";

function CuteRobotIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      focusable="false"
      className={cn("size-5 shrink-0", className)}
    >
      <rect
        x="8.2"
        y="19"
        width="3.2"
        height="2.4"
        rx="1.2"
        fill="#FFFFFF"
        stroke="#C5D0DC"
        strokeWidth="1.1"
      />
      <rect
        x="12.6"
        y="19"
        width="3.2"
        height="2.4"
        rx="1.2"
        fill="#FFFFFF"
        stroke="#C5D0DC"
        strokeWidth="1.1"
      />
      <rect
        x="6.8"
        y="13.4"
        width="10.4"
        height="6.8"
        rx="3.2"
        fill="#FFFFFF"
        stroke="#C5D0DC"
        strokeWidth="1.1"
      />
      <ellipse
        cx="5.4"
        cy="17"
        rx="1.4"
        ry="1.8"
        fill="#FFFFFF"
        stroke="#C5D0DC"
        strokeWidth="1.1"
      />
      <ellipse
        cx="18.6"
        cy="17"
        rx="1.4"
        ry="1.8"
        fill="#FFFFFF"
        stroke="#C5D0DC"
        strokeWidth="1.1"
      />
      <ellipse
        cx="12"
        cy="8.4"
        rx="6.4"
        ry="5.8"
        fill="#FFFFFF"
        stroke="#C5D0DC"
        strokeWidth="1.1"
      />
      <circle cx="9.4" cy="8.8" r="1" fill="#2B2F36" />
      <circle cx="14.6" cy="8.8" r="1" fill="#2B2F36" />
      <path
        d="M10.2 10.9c.5.6 1.1.9 1.8.9s1.3-.3 1.8-.9"
        stroke="#2B2F36"
        strokeWidth="1"
        strokeLinecap="round"
      />
      <path
        d="M12 17.7l-1.1-1c-.4-.4-.7-.8-.7-1.2a.9.9 0 0 1 1.5-.6l.3.3.3-.3a.9.9 0 0 1 1.5.6c0 .4-.3.8-.7 1.2l-1.1 1Z"
        fill="#FF8FA3"
      />
    </svg>
  );
}

export function WorkspaceHeader({ className }: { className?: string }) {
  const { t, locale } = useI18n();
  const collapsedBrand = locale === "zh-CN" ? "易" : "XE";
  const appName = t.pages.appName;
  const { isMobile } = useSidebar();
  const isSidebarOpen = useWorkspaceSidebarExpanded();
  const pathname = usePathname();
  return (
    <>
      <div
        className={cn(
          "group/workspace-header flex h-12 flex-col justify-center",
          className,
        )}
      >
        {!isSidebarOpen ? (
          <div className="group-has-data-[collapsible=icon]/sidebar-wrapper:-translate-y flex w-full cursor-pointer items-center justify-center">
            <div
              className={cn(
                "text-primary block pt-1 font-serif group-hover/workspace-header:hidden",
                isMobile && "hidden",
              )}
            >
              {collapsedBrand}
            </div>
            <WorkspaceSidebarTrigger
              className={cn(
                "pl-2",
                !isMobile && "hidden group-hover/workspace-header:block",
              )}
            />
          </div>
        ) : (
          <div className="flex items-center justify-between gap-2">
            {env.NEXT_PUBLIC_STATIC_WEBSITE_ONLY === "true" ? (
              <Link
                href="/"
                className="text-primary ml-2 flex items-center gap-1.5 font-serif"
              >
                <CuteRobotIcon />
                <span>{appName}</span>
              </Link>
            ) : (
              <div className="text-primary ml-2 flex cursor-default items-center gap-1.5 font-serif">
                <CuteRobotIcon />
                <span>{appName}</span>
              </div>
            )}
            <WorkspaceSidebarTrigger />
          </div>
        )}
      </div>
      <SidebarMenu>
        <SidebarMenuItem>
          <SidebarMenuButton
            isActive={pathname === "/workspace/chats/new"}
            asChild
          >
            <Link className="text-muted-foreground" href="/workspace/chats/new">
              <MessageSquarePlus size={16} />
              <span>{t.sidebar.newChat}</span>
            </Link>
          </SidebarMenuButton>
        </SidebarMenuItem>
      </SidebarMenu>
    </>
  );
}
