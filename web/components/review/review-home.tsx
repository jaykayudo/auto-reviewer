"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { GitPullRequestIcon } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";

import { RunProgress } from "@/components/run-progress";
import { UrlStart } from "@/components/url-start";
import { api } from "@/lib/api";

const PR_URL = /^(https?:\/\/)?(www\.)?github\.com\/[\w.-]+\/[\w.-]+\/pull\/\d+([/?#].*)?$/i;
const resultHref = (id: string) => `/review/${id}`;

export function ReviewHome() {
  const router = useRouter();
  const qc = useQueryClient();
  const runId = useSearchParams().get("run");
  const start = useMutation({
    mutationFn: ({ url, instructions }: { url: string; instructions?: string }) => api.reviews.start(url, instructions),
    onSuccess: ({ run_id }) => {
      qc.invalidateQueries({ queryKey: ["runs"] });
      router.push(`/review?run=${run_id}`);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  if (runId) {
    return <RunProgress key={runId} runId={runId} resultHref={resultHref} onReset={() => router.push("/review")} />;
  }
  return (
    <UrlStart
      icon={GitPullRequestIcon}
      title="Review a pull request"
      description="Paste a pull request link. The agent reads the change and its context, then drafts a general review and inline comments for you to edit before anything is posted."
      placeholder="https://github.com/owner/repo/pull/123"
      pattern={PR_URL}
      invalidMessage="That doesn't look like a GitHub pull request link."
      submitLabel="Review"
      pending={start.isPending}
      onSubmit={(url, instructions) => start.mutate({ url, instructions })}
    />
  );
}
