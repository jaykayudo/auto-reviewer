import { Suspense } from "react";

import { HistorySidebar, HistorySidebarSkeleton } from "@/components/history-sidebar";

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-0 flex-1">
      <Suspense fallback={<HistorySidebarSkeleton />}>
        <HistorySidebar kind="review" />
      </Suspense>
      <section className="min-w-0 flex-1 overflow-y-auto">{children}</section>
    </div>
  );
}
