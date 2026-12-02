"use client";

import { GitPullRequestIcon, MessageSquareTextIcon, ScanEyeIcon, SettingsIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense } from "react";

import { AccountSwitcher } from "@/components/account-switcher";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const tabs = [
  { href: "/review", label: "Review", icon: GitPullRequestIcon },
  { href: "/contribute", label: "Contribute", icon: MessageSquareTextIcon },
];

function NavLinks({ pathname }: { pathname: string | null }) {
  return (
    <nav aria-label="Sections" className="flex items-center gap-1 rounded-lg bg-muted p-1">
      {tabs.map(({ href, label, icon: Icon }) => {
        const active = !!pathname && (pathname === href || pathname.startsWith(`${href}/`));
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
  );
}

function SettingsLink({ pathname }: { pathname: string | null }) {
  const active = pathname === "/settings";
  return (
    <Link
      href="/settings"
      aria-label="Settings"
      aria-current={active ? "page" : undefined}
      className={cn(buttonVariants({ variant: "ghost", size: "icon" }), active && "bg-muted")}
    >
      <SettingsIcon />
    </Link>
  );
}

// usePathname is request-time data on dynamic routes, so it lives under Suspense
// with a static fallback (no highlighting) for the prerendered shell.
function CurrentNav() {
  return <NavLinks pathname={usePathname()} />;
}
function CurrentSettingsLink() {
  return <SettingsLink pathname={usePathname()} />;
}

export function AppHeader() {
  return (
    <header className="sticky top-0 z-30 border-b bg-background/85 backdrop-blur supports-[backdrop-filter]:bg-background/70">
      <div className="mx-auto flex h-14 max-w-[1400px] items-center gap-6 px-4">
        <Link href="/review" className="flex items-center gap-2 font-semibold tracking-tight">
          <ScanEyeIcon className="size-5 text-primary" aria-hidden />
          Auto Reviewer
        </Link>

        <Suspense fallback={<NavLinks pathname={null} />}>
          <CurrentNav />
        </Suspense>

        <div className="ml-auto flex items-center gap-2">
          <AccountSwitcher />
          <Suspense fallback={<SettingsLink pathname={null} />}>
            <CurrentSettingsLink />
          </Suspense>
        </div>
      </div>
    </header>
  );
}
