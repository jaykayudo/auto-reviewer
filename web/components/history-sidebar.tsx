"use client";

import { HistoryIcon, LoaderCircleIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { StatusBadge } from "@/components/status-badge";
import { useActiveRuns, useIssueHistory, useReviewHistory } from "@/hooks/queries";
import { projectName, timeAgo } from "@/lib/format";
import type { ItemStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

type Kind = "review" | "issue";

interface Item {
  id: string;
  href: string;
  title: string;
  ref: string;
  status: ItemStatus;
  createdAt: string;
}

const filters: { value: ItemStatus | undefined; label: string }[] = [
  { value: undefined, label: "All" },
  { value: "draft", label: "Drafts" },
  { value: "published", label: "Published" },
];

function useItems(kind: Kind, status: ItemStatus | undefined): { items: Item[] | undefined; error: Error | null } {
  const reviews = useReviewHistory(status, kind === "review");
  const issues = useIssueHistory(status, kind === "issue");
  if (kind === "review") {
    return {
      error: reviews.error,
      items: reviews.data?.map((r) => ({
        id: r.id,
        href: `/review/${r.id}`,
        title: r.pr_title || `Pull request #${r.pr_number}`,
        ref: `${projectName(r.project)}#${r.pr_number}`,
        status: r.status,
        createdAt: r.created_at,
      })),
    };
  }
  return {
    error: issues.error,
    items: issues.data?.map((c) => ({
      id: c.id,
      href: `/contribute/${c.id}`,
      title: c.issue_title || `Issue #${c.issue_number}`,
      ref: `${projectName(c.project)}#${c.issue_number}`,
      status: c.status,
      createdAt: c.created_at,
    })),
  };
}

export function HistorySidebar({ kind }: { kind: Kind }) {
  const pathname = usePathname();
  const [status, setStatus] = useState<ItemStatus | undefined>(undefined);
  const { items, error } = useItems(kind, status);
  const { data: running } = useActiveRuns(kind);
  const base = kind === "review" ? "/review" : "/contribute";

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-r bg-muted/30" aria-label="History">
      <div className="flex items-center gap-2 px-4 pt-4 pb-2 text-sm font-medium">
        <HistoryIcon className="size-4 text-muted-foreground" aria-hidden />
        History
      </div>
      <div className="flex gap-1 px-3 pb-2" role="group" aria-label="Filter history">
        {filters.map((f) => (
          <button
            key={f.label}
            type="button"
            onClick={() => setStatus(f.value)}
            aria-pressed={status === f.value}
            className={cn(
              "rounded-md px-2 py-1 text-xs text-muted-foreground transition-colors hover:text-foreground",
              status === f.value && "bg-background text-foreground shadow-sm",
            )}
          >
            {f.label}
          </button>
        ))}
      </div>

      <nav className="flex-1 overflow-y-auto px-2 pb-4">
        {running?.map((run) => (
          <Link
            key={run.id}
            href={`${base}?run=${run.id}`}
            className="mb-1 flex items-start gap-2 rounded-lg px-2 py-2 text-sm hover:bg-background"
          >
            <LoaderCircleIcon className="mt-0.5 size-4 shrink-0 animate-spin text-primary" aria-hidden />
            <span className="min-w-0">
              <span className="block truncate font-medium">Running…</span>
              <span className="block truncate text-xs text-muted-foreground">{run.url.replace("https://github.com/", "")}</span>
            </span>
          </Link>
        ))}

        {error && <p className="px-2 py-3 text-xs text-destructive">{error.message}</p>}
        {items === undefined && !error && (
          <div className="space-y-2 px-2 pt-1">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-12 animate-pulse rounded-lg bg-muted" />
            ))}
          </div>
        )}
        {items?.length === 0 && !running?.length && (
          <p className="px-2 py-3 text-xs text-muted-foreground">
            {kind === "review" ? "Reviews you generate appear here." : "Issue comments you draft appear here."}
          </p>
        )}
        {items?.map((item) => {
          const active = pathname === item.href;
          return (
            <Link
              key={item.id}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={cn(
                "mb-1 block rounded-lg px-2 py-2 text-sm transition-colors hover:bg-background",
                active && "bg-background shadow-sm",
              )}
            >
              <span className="block truncate font-medium">{item.title}</span>
              <span className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                <span className="truncate">{item.ref}</span>
                <span aria-hidden>·</span>
                <time dateTime={item.createdAt} className="shrink-0">
                  {timeAgo(item.createdAt)}
                </time>
                <span className="ml-auto shrink-0">
                  <StatusBadge status={item.status} />
                </span>
              </span>
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}

export function HistorySidebarSkeleton() {
  return (
    <aside className="flex h-full w-72 shrink-0 flex-col gap-2 border-r bg-muted/30 p-4" aria-label="History">
      <div className="h-4 w-20 animate-pulse rounded bg-muted" />
      <div className="mt-2 h-12 animate-pulse rounded-lg bg-muted" />
      <div className="h-12 animate-pulse rounded-lg bg-muted" />
    </aside>
  );
}
