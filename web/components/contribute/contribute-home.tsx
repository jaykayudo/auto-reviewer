"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { MessageSquareTextIcon } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";

import { RunProgress } from "@/components/run-progress";
import { UrlStart } from "@/components/url-start";
import { api } from "@/lib/api";

const ISSUE_URL = /^(https?:\/\/)?(www\.)?github\.com\/[\w.-]+\/[\w.-]+\/issues\/\d+([/?#].*)?$/i;
const resultHref = (id: string) => `/contribute/${id}`;

export function ContributeHome() {
  const router = useRouter();
  const qc = useQueryClient();
  const runId = useSearchParams().get("run");
  const start = useMutation({
    mutationFn: ({ url, instructions }: { url: string; instructions?: string }) => api.issues.start(url, instructions),
    onSuccess: ({ run_id }) => {
      qc.invalidateQueries({ queryKey: ["runs"] });
      router.push(`/contribute?run=${run_id}`);
    },
    onError: (e: Error) => toast.error(e.message),
  });

  if (runId) {
    return <RunProgress key={runId} runId={runId} resultHref={resultHref} onReset={() => router.push("/contribute")} />;
  }
  return (
    <UrlStart
      icon={MessageSquareTextIcon}
      title="Ask to work on an issue"
      description="Paste an issue link. The agent reads the issue, its discussion, the contributing guidelines and the relevant code, then drafts a short comment with a proposed approach that asks to be assigned."
      placeholder="https://github.com/owner/repo/issues/123"
      pattern={ISSUE_URL}
      invalidMessage="That doesn't look like a GitHub issue link."
      submitLabel="Draft comment"
      pending={start.isPending}
      onSubmit={(url, instructions) => start.mutate({ url, instructions })}
    />
  );
}
