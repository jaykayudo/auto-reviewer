import { HistorySidebar } from "@/components/history-sidebar";

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-0 flex-1">
      <HistorySidebar kind="review" />
      <section className="min-w-0 flex-1 overflow-y-auto">{children}</section>
    </div>
  );
}
