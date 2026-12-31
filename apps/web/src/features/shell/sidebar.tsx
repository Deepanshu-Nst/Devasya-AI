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

const EXPANDED_WIDTH = 248;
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
      className="bg-sidebar text-sidebar-foreground border-sidebar-border hidden shrink-0 flex-col gap-4 overflow-hidden border-r p-2.5 md:flex"
    >
      <div className="flex h-9 items-center">
        <Brand collapsed={collapsed} />
      </div>
      <div className="flex flex-col gap-2">
        <NewConversationButton collapsed={collapsed} />
        <NavList collapsed={collapsed} />
      </div>
      <div className="flex min-h-0 flex-1 flex-col">
        {collapsed ? null : <RecentConversations />}
      </div>
      <div className="flex flex-col gap-1">
        <ApiUnreachableAlert collapsed={collapsed} />
        <Separator className="bg-sidebar-border mb-1" />
        <SettingsNavLink collapsed={collapsed} />
        <Button
          variant="ghost"
          size={collapsed ? "icon" : "sm"}
          className={
            collapsed
              ? "text-muted-foreground size-8 self-center"
              : "text-muted-foreground hover:bg-sidebar-accent/60 h-8 justify-start gap-2.5 px-2.5 text-sm font-medium"
          }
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
