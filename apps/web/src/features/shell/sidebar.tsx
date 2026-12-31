"use client";

import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { motion } from "motion/react";
import { useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { Separator } from "@devasya/ui/components/separator";
import { Tooltip, TooltipContent, TooltipTrigger } from "@devasya/ui/components/tooltip";
import { cn } from "@devasya/ui/lib/utils";

import { useUiStore } from "@/stores/ui-store";

import { ApiUnreachableAlert } from "./api-status";
import { Brand } from "./brand";
import { NavList, SettingsNavLink } from "./nav-list";
import { NewConversationButton, RecentConversations, SidebarSearch } from "./recent-conversations";

const EXPANDED_WIDTH = 260;
const COLLAPSED_WIDTH = 56;

function CollapseButton({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const label = collapsed ? "Expand sidebar" : "Collapse sidebar";
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="text-muted-foreground hover:bg-sidebar-accent/60 hover:text-foreground size-8"
          aria-label={label}
          aria-pressed={collapsed}
          onClick={onToggle}
        >
          {collapsed ? <PanelLeftOpen aria-hidden="true" /> : <PanelLeftClose aria-hidden="true" />}
        </Button>
      </TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  );
}

export function Sidebar() {
  const collapsed = useUiStore((state) => state.sidebarCollapsed);
  const toggleSidebar = useUiStore((state) => state.toggleSidebar);
  const [search, setSearch] = useState("");

  return (
    <motion.aside
      aria-label="Sidebar"
      initial={false}
      animate={{ width: collapsed ? COLLAPSED_WIDTH : EXPANDED_WIDTH }}
      transition={{ duration: 0.16, ease: "easeOut" }}
      style={{ width: EXPANDED_WIDTH }}
      className="bg-sidebar text-sidebar-foreground border-sidebar-border hidden shrink-0 flex-col gap-3 overflow-hidden border-r p-2.5 md:flex"
    >
      <div
        className={cn(
          "flex items-center",
          collapsed ? "flex-col gap-2" : "h-9 justify-between gap-2",
        )}
      >
        <Brand collapsed={collapsed} />
        <CollapseButton collapsed={collapsed} onToggle={toggleSidebar} />
      </div>
      <div className="flex flex-col gap-2">
        <NewConversationButton collapsed={collapsed} />
        {collapsed ? null : <SidebarSearch value={search} onChange={setSearch} />}
      </div>
      <NavList collapsed={collapsed} />
      <div className="flex min-h-0 flex-1 flex-col">
        {collapsed ? null : <RecentConversations filter={search} />}
      </div>
      <div className="flex flex-col gap-1">
        <ApiUnreachableAlert collapsed={collapsed} />
        <Separator className="bg-sidebar-border mb-1" />
        <SettingsNavLink collapsed={collapsed} />
      </div>
    </motion.aside>
  );
}
