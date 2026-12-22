"use client";

import { Menu } from "lucide-react";
import { useState } from "react";

import { Button } from "@devasya/ui/components/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@devasya/ui/components/sheet";

import { Brand } from "./brand";
import { ApiUnreachableAlert } from "./api-status";
import { NavList, SettingsNavLink } from "./nav-list";
import { NewConversationButton, RecentConversations } from "./recent-conversations";

export function MobileNav() {
  const [open, setOpen] = useState(false);

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon" className="md:hidden" aria-label="Open navigation">
          <Menu aria-hidden="true" />
        </Button>
      </SheetTrigger>
      <SheetContent side="left" className="flex flex-col gap-3 p-2">
        <SheetHeader className="p-0">
          <SheetTitle className="sr-only">Navigation</SheetTitle>
          <SheetDescription className="sr-only">Move between Devasya sections.</SheetDescription>
          <div className="flex h-10 items-center">
            <Brand />
          </div>
        </SheetHeader>
        <NewConversationButton onNavigate={() => setOpen(false)} />
        <NavList onNavigate={() => setOpen(false)} />
        <RecentConversations onNavigate={() => setOpen(false)} />
        <div className="mt-auto flex flex-col gap-2">
          <ApiUnreachableAlert />
          <SettingsNavLink onNavigate={() => setOpen(false)} />
        </div>
      </SheetContent>
    </Sheet>
  );
}
