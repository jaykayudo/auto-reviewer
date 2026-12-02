"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FolderGitIcon, LoaderCircleIcon, SparklesIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useProjects } from "@/hooks/queries";
import { api } from "@/lib/api";
import { formatBytes, timeAgo } from "@/lib/format";

export function ProjectsCard() {
  const qc = useQueryClient();
  const { data: projects, error, isPending } = useProjects();
  const [deleting, setDeleting] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["projects"] });

  const gc = useMutation({
    mutationFn: api.projects.gc,
    onSuccess: ({ before_bytes, after_bytes }) => {
      const freed = before_bytes - after_bytes;
      toast.success(freed > 0 ? `Freed ${formatBytes(freed)}` : "Already compact");
      refresh();
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const remove = useMutation({
    mutationFn: api.projects.remove,
    onSuccess: () => {
      toast.success("Clone deleted");
      refresh();
    },
    onError: (e: Error) => toast.error(e.message),
    onSettled: () => setDeleting(null),
  });

  const total = projects?.reduce((n, p) => n + (p.size_bytes ?? 0), 0) ?? 0;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Cloned repositories</CardTitle>
        <CardDescription>
          Repositories are cloned into the projects folder and reused by later runs
          {projects?.length ? ` (${formatBytes(total)} in total)` : ""}. Deleting a clone keeps its drafts and history.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {error && <p className="text-sm text-destructive">{error.message}</p>}
        {isPending && <div className="h-14 animate-pulse rounded-lg bg-muted" />}
        {projects?.length === 0 && <p className="text-sm text-muted-foreground">Nothing cloned yet.</p>}
        {!!projects?.length && (
          <ul className="divide-y rounded-lg border">
            {projects.map((p) => (
              <li key={p.slug} className="flex items-center gap-3 px-3 py-3">
                <FolderGitIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">
                    {p.owner}/{p.repo}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {p.cloned ? formatBytes(p.size_bytes ?? 0) : "not on disk"}
                    {p.last_synced_at && <> · synced {timeAgo(p.last_synced_at)}</>}
                    {p.busy && <> · in use by a run</>}
                  </p>
                </div>
                {p.cloned && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => gc.mutate(p.slug)}
                    disabled={p.busy || (gc.isPending && gc.variables === p.slug)}
                  >
                    {gc.isPending && gc.variables === p.slug ? (
                      <LoaderCircleIcon className="animate-spin" aria-hidden />
                    ) : (
                      <SparklesIcon aria-hidden />
                    )}
                    Clean up
                  </Button>
                )}
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Delete the clone of ${p.owner}/${p.repo}`}
                  onClick={() => setDeleting(p.slug)}
                  disabled={p.busy}
                >
                  <Trash2Icon />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>

      <Dialog open={deleting !== null} onOpenChange={(o) => !o && !remove.isPending && setDeleting(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this clone?</DialogTitle>
            <DialogDescription>
              The local copy of {deleting?.replace("_", "/")} is removed. Drafts and history stay, and the next review or
              comment on this repository clones it again.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
            <Button variant="destructive" onClick={() => deleting && remove.mutate(deleting)} disabled={remove.isPending}>
              Delete clone
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
