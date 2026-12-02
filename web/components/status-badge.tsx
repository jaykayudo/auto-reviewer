import { Badge } from "@/components/ui/badge";
import type { ItemStatus } from "@/lib/types";

const styles: Record<ItemStatus, { label: string; className: string }> = {
  draft: { label: "Draft", className: "bg-amber-500/12 text-amber-700 dark:text-amber-400" },
  published: { label: "Published", className: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-400" },
  failed: { label: "Failed", className: "bg-destructive/10 text-destructive" },
};

export function StatusBadge({ status }: { status: ItemStatus }) {
  const s = styles[status];
  return (
    <Badge variant="secondary" className={s.className}>
      {s.label}
    </Badge>
  );
}
