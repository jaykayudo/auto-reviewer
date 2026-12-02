"use client";

import { GitPullRequestIcon, MessageSquareTextIcon, ScanEyeIcon, SettingsIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { AccountSwitcher } from "@/components/account-switcher";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const tabs = [
  { href: "/review", label: "Review", icon: GitPullRequestIcon },
  { href: "/contribute", label: "Contribute", icon: MessageSquareTextIcon },
];

export function AppHeader() {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-30 border-b bg-background/85 backdrop-blur supports-[backdrop-filter]:bg-background/70">
      <div className="mx-auto flex h-14 max-w-[1400px] items-center gap-6 px-4">
        <Link href="/review" className="flex items-center gap-2 font-semibold tracking-tight">
          <ScanEyeIcon className="size-5 text-primary" aria-hidden />
          Auto Reviewer
        </Link>

        <nav aria-label="Sections" className="flex items-center gap-1 rounded-lg bg-muted p-1">
          {tabs.map(({ href, label, icon: Icon }) => {
            const active = pathname === href || pathname.startsWith(`${href}/`);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex items-center gap-1.5 rounded-md px-3 py-1 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground",
                  active && "bg-background text-foreground shadow-sm",
                )}
              >
                <Icon className="size-4" aria-hidden />
                {label}
              </Link>
            );
          })}
        </nav>

        <div className="ml-auto flex items-center gap-2">
          <AccountSwitcher />
          <Link
            href="/settings"
            aria-label="Settings"
            aria-current={pathname === "/settings" ? "page" : undefined}
            className={cn(
              buttonVariants({ variant: "ghost", size: "icon" }),
              pathname === "/settings" && "bg-muted",
            )}
          >
            <SettingsIcon />
          </Link>
        </div>
      </div>
    </header>
  );
}
