"use client";

import { useQuery } from "@tanstack/react-query";

import { Badge } from "@/components/ui/badge";
import { API_URL } from "@/lib/config";

export default function Home() {
  const health = useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      const res = await fetch(`${API_URL}/health`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return (await res.json()) as { status: string };
    },
    retry: false,
  });

  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-4 p-8">
      <h1 className="text-3xl font-semibold tracking-tight">Auto Reviewer</h1>
      <p className="text-muted-foreground">Review and Contribute tabs arrive in later phases.</p>
      <div className="flex items-center gap-2 text-sm">
        <span>Backend:</span>
        {health.isPending ? (
          <Badge variant="secondary">checking…</Badge>
        ) : health.isError ? (
          <Badge variant="destructive">unreachable ({API_URL})</Badge>
        ) : (
          <Badge>{health.data.status}</Badge>
        )}
      </div>
    </main>
  );
}
