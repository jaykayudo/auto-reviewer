"use client";

import { ChevronDownIcon, CircleAlertIcon, PlusIcon, UserRoundIcon, UsersIcon } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Button, buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAccountMutations, useAccounts } from "@/hooks/queries";

export function AccountSwitcher() {
  const router = useRouter();
  const { data: accounts, isPending } = useAccounts();
  const { setActive } = useAccountMutations();

  if (isPending) return <div className="h-8 w-32 animate-pulse rounded-lg bg-muted" />;

  if (!accounts?.length) {
    return (
      <Link href="/settings" className={buttonVariants({ variant: "outline", size: "sm" })}>
        <PlusIcon />
        Add GitHub account
      </Link>
    );
  }

  const active = accounts.find((a) => a.active) ?? accounts[0];

  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="outline" size="sm" />}>
        <UserRoundIcon aria-hidden />
        <span className="max-w-40 truncate">@{active.username}</span>
        {!active.token_found && <CircleAlertIcon className="text-destructive" aria-label="Token missing" />}
        <ChevronDownIcon className="text-muted-foreground" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuGroup>
          <DropdownMenuLabel>Act as GitHub account</DropdownMenuLabel>
          <DropdownMenuRadioGroup
            value={active.username}
            onValueChange={(username) => username !== active.username && setActive.mutate(String(username))}
          >
            {accounts.map((a) => (
              <DropdownMenuRadioItem key={a.username} value={a.username} closeOnClick>
                <span className="truncate">@{a.username}</span>
                {!a.token_found && (
                  <span className="ml-auto flex items-center gap-1 text-xs text-destructive">
                    <CircleAlertIcon className="size-3.5" aria-hidden />
                    no token
                  </span>
                )}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => router.push("/settings")}>
          <UsersIcon aria-hidden />
          Manage accounts
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
