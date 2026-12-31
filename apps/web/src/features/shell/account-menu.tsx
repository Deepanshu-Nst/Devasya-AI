"use client";

import { Check, LogOut, Settings } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import { Avatar, AvatarFallback, AvatarImage } from "@devasya/ui/components/avatar";
import { Badge } from "@devasya/ui/components/badge";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@devasya/ui/components/dropdown-menu";

import { initialsOf } from "@/lib/auth/claims";

import { useSession } from "../auth/session-provider";
import { useWorkspaceState } from "../workspace/workspace-provider";

/** Account details come only from verified claims and the API profile. */
export function AccountMenu() {
  const { user, clearLocalUserData } = useSession();
  const workspace = useWorkspaceState();
  const formRef = useRef<HTMLFormElement>(null);
  const [signingOut, setSigningOut] = useState(false);

  const ready = workspace.status === "ready" ? workspace : null;
  const displayName = ready?.profile.display_name ?? user.displayName;
  const email = ready?.profile.email ?? user.email;
  const avatarUrl = ready?.profile.avatar_url ?? user.avatarUrl;
  const label = displayName ?? email ?? "Account";

  async function signOut() {
    setSigningOut(true);
    try {
      // Wipe cached data first so nothing of this user survives the redirect.
      await clearLocalUserData();
    } finally {
      formRef.current?.submit();
    }
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label={`Account menu for ${label}`}
          className="focus-visible:ring-ring bg-brand-gradient hover:shadow-glow rounded-full p-[1.5px] shadow-xs transition-shadow outline-none focus-visible:ring-2"
        >
          <Avatar className="ring-background ring-[1.5px]">
            {avatarUrl ? <AvatarImage src={avatarUrl} alt="" /> : null}
            <AvatarFallback>{initialsOf(displayName, email)}</AvatarFallback>
          </Avatar>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-64">
          <DropdownMenuLabel className="flex flex-col gap-0.5">
            <span className="truncate">{displayName ?? email ?? "Signed in"}</span>
            {displayName && email ? (
              <span className="text-muted-foreground truncate text-xs font-normal">{email}</span>
            ) : null}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuLabel className="text-muted-foreground text-xs font-normal">
            Workspace
          </DropdownMenuLabel>
          {ready ? (
            ready.workspaces.map((item) => (
              <DropdownMenuItem
                key={item.id}
                onSelect={() => ready.selectWorkspace(item.id)}
                aria-current={item.id === ready.workspace.id ? "true" : undefined}
              >
                <span
                  aria-hidden="true"
                  className="bg-accent-subtle text-accent text-2xs flex size-5 shrink-0 items-center justify-center rounded-[5px] font-semibold uppercase"
                >
                  {item.name.trim().charAt(0) || "W"}
                </span>
                <span className="flex-1 truncate">{item.name}</span>
                {item.is_sample ? <Badge variant="accent">Sample</Badge> : null}
                {item.id === ready.workspace.id ? <Check aria-hidden="true" /> : null}
              </DropdownMenuItem>
            ))
          ) : (
            <DropdownMenuItem disabled>
              {workspace.status === "error" ? "Workspace unavailable" : "Loading…"}
            </DropdownMenuItem>
          )}
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>
            <Link href="/settings">
              <Settings aria-hidden="true" />
              Settings
            </Link>
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            disabled={signingOut}
            onSelect={(event) => {
              event.preventDefault();
              void signOut();
            }}
          >
            <LogOut aria-hidden="true" />
            {signingOut ? "Signing out…" : "Sign out"}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <form ref={formRef} action="/auth/sign-out" method="post" hidden />
    </>
  );
}
