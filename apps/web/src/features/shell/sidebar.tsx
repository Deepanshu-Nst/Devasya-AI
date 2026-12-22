"use client";

import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { motion } from "motion/react";

import { Button } from "@devasya/ui/components/button";
import { Separator } from "@devasya/ui/components/separator";

import { useUiStore } from "@/stores/ui-store";

import { ApiUnreachableAlert } from "./api-status";
import { Brand } from "./brand";
import { NavList, SettingsNavLink } from "./nav-list";
import { NewConversationButton, RecentConversations } from "./recent-conversations";

const EXPANDED_WIDTH = 232;
const COLLAPSED_WIDTH = 56;

export function Sidebar() {
  const collapsed = useUiStore((state) => state.sidebarCollapsed);
  const toggleSidebar = useUiStore((state) => state.toggleSidebar);

  return (
    <motion.aside
      aria-label="Sidebar"
      initial={false}
      animate={{ width: collapsed ? COLLAPSED_WIDTH : EXPANDED_WIDTH }}
      transition={{ duration: 0.18, ease: "easeOut" }}
      style={{ width: EXPANDED_WIDTH }}
      className="bg-sidebar text-sidebar-foreground hidden shrink-0 flex-col gap-3 overflow-hidden border-r p-2 md:flex"
    >
      <div className="flex h-10 items-center px-1">
        <Brand collapsed={collapsed} />
      </div>
      <NewConversationButton collapsed={collapsed} />
      <NavList collapsed={collapsed} />
      <div className="flex min-h-0 flex-1 flex-col">
        {collapsed ? null : <RecentConversations />}
      </div>
      <div className="flex flex-col gap-2">
        <ApiUnreachableAlert collapsed={collapsed} />
        <Separator />
        <SettingsNavLink collapsed={collapsed} />
        <Button
          variant="ghost"
          size={collapsed ? "icon" : "sm"}
          className={collapsed ? "self-center" : "text-muted-foreground justify-start"}
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-pressed={collapsed}
          onClick={toggleSidebar}
        >
          {collapsed ? (
            <PanelLeftOpen aria-hidden="true" />
          ) : (
            <>
              <PanelLeftClose aria-hidden="true" />
              Collapse
            </>
          )}
        </Button>
      </div>
    </motion.aside>
  );
}
