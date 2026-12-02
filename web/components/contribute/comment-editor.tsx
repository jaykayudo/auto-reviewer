"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftIcon,
  CheckIcon,
  ExternalLinkIcon,
  GitPullRequestIcon,
  LoaderCircleIcon,
  RefreshCwIcon,
  SendIcon,
  TriangleAlertIcon,
  UserRoundCheckIcon,
  UsersIcon,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useCallback, useState } from "react";
import { toast } from "sonner";

import { Markdown } from "@/components/markdown";
import { MarkdownEditor } from "@/components/markdown-editor";
import { EditorSkeleton } from "@/components/review/editor-skeleton";
import { SaveIndicator } from "@/components/save-indicator";
import { StatusBadge } from "@/components/status-badge";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { useAccounts, useIssueComment } from "@/hooks/queries";
import { useAutosave } from "@/hooks/use-autosave";
import { ApiError, api } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import type { IssueCommentDocument, IssuePrechecks } from "@/lib/types";
import { cn } from "@/lib/utils";

const ISSUE_URL_PARTS = /github\.com\/([^/]+)\/([^/]+)\/issues\/(\d+)/;

function Prechecks({ p }: { p: IssuePrechecks }) {
  const facts: { icon: typeof UsersIcon; text: string }[] = [];
  if (p.assignees.length) facts.push({ icon: UserRoundCheckIcon, text: `Assigned to ${p.assignees.map((a) => `@${a}`).join(", ")}` });
  if (p.competing_requests.length) facts.push({ icon: UsersIcon, text: `Already asked: ${p.competing_requests.join(", ")}` });
  if (p.linked_prs.length) facts.push({ icon: GitPullRequestIcon, text: `Open pull requests: ${p.linked_prs.join(", ")}` });

  if (!p.warnings.length && !facts.length) {
    return (
      <p className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-800 dark:text-emerald-300">
        <CheckIcon className="size-4" aria-hidden />
        The issue is open, unassigned, and nobody else has asked to work on it.
      </p>
    );
  }
  return (
    <div className="space-y-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-900 dark:text-amber-200">
      {p.warnings.map((w) => (
        <p key={w} className="flex items-start gap-2 font-medium">
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
          {w}
        </p>
      ))}
      {facts.length > 0 && (
        <ul className="space-y-1 pl-6 text-xs">
          {facts.map(({ icon: Icon, text }) => (
            <li key={text} className="flex items-start gap-1.5">
              <Icon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              {text}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RegenerateDialog({ id, open, onOpenChange }: { id: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const router = useRouter();
  const qc = useQueryClient();
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const { run_id } = await api.issues.regenerate(id, instructions.trim() || undefined);
      qc.invalidateQueries({ queryKey: ["runs"] });
      router.push(`/contribute?run=${run_id}`);
    } catch (e) {
      toast.error((e as Error).message);
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Regenerate this comment</DialogTitle>
          <DialogDescription>The agent drafts a new comment for the same issue. This draft stays as it is.</DialogDescription>
        </DialogHeader>
        <Textarea
          aria-label="Extra instructions"
          placeholder="Optional: what should it do differently? e.g. Shorter, and mention I can finish this week."
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          rows={4}
        />
        <DialogFooter>
          <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
          <Button onClick={run} disabled={busy}>
            <RefreshCwIcon className={busy ? "animate-spin" : undefined} aria-hidden />
            Regenerate
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function CommentEditorRoute({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <CommentEditorLoader id={id} />;
}

function CommentEditorLoader({ id }: { id: string }) {
  const { data, error, isPending } = useIssueComment(id);
  if (isPending) return <EditorSkeleton />;
  if (error || !data) {
    const missing = error instanceof ApiError && error.status === 404;
    return (
      <div className="mx-auto max-w-xl px-6 py-16 text-center">
        <p className="text-sm text-muted-foreground">{missing ? "This comment draft doesn't exist." : error?.message}</p>
        <Link href="/contribute" className={cn(buttonVariants({ variant: "outline", size: "sm" }), "mt-4")}>
          <ArrowLeftIcon aria-hidden />
          Back to Contribute
        </Link>
      </div>
    );
  }
  return <CommentEditor key={`${data.document.id}:${data.document.status}`} doc={data.document} />;
}

function CommentEditor({ doc }: { doc: IssueCommentDocument }) {
  const qc = useQueryClient();
  const [body, setBody] = useState(doc.body);
  const save = useCallback((text: string) => api.issues.update(doc.id, text), [doc.id]);
  const { state: saveState, schedule, flush } = useAutosave(save);
  const { data: accounts } = useAccounts();
  const [confirm, setConfirm] = useState(false);
  const [posting, setPosting] = useState(false);
  const [regenerating, setRegenerating] = useState(false);

  const readOnly = doc.status === "published";
  const [, owner, repo, number] = ISSUE_URL_PARTS.exec(doc.issue_url) ?? [];
  const account = accounts?.find((a) => a.username === doc.account);
  const canPost = !!doc.account && account?.token_found !== false && !!body.trim();
  const words = body.trim() ? body.trim().split(/\s+/).length : 0;

  const post = async () => {
    setPosting(true);
    try {
      await flush();
      const res = await api.issues.publish(doc.id);
      setConfirm(false);
      toast.success("Comment posted to GitHub", {
        action: { label: "View", onClick: () => window.open(res.url, "_blank", "noreferrer") },
      });
      await qc.invalidateQueries({ queryKey: ["issue", doc.id] });
      qc.invalidateQueries({ queryKey: ["issues"] });
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setPosting(false);
    }
  };

  return (
    <div className="flex min-h-full flex-col">
      <div className="mx-auto w-full max-w-3xl flex-1 space-y-6 px-6 pt-8 pb-28">
        <header className="space-y-2">
          <div className="flex items-start gap-3">
            <h1 className="min-w-0 flex-1 text-xl font-semibold tracking-tight">{doc.issue_title || `Issue #${doc.issue_number}`}</h1>
            <StatusBadge status={doc.status} />
          </div>
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
            <a
              href={doc.issue_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 hover:text-foreground hover:underline"
            >
              {owner ? `${owner}/${repo}#${number}` : `#${doc.issue_number}`}
              <ExternalLinkIcon className="size-3.5" aria-hidden />
            </a>
            <span>{doc.prechecks.state === "closed" ? "Closed" : "Open"}</span>
            {doc.account && <span>as @{doc.account}</span>}
            <span>
              {doc.agent ?? "agent"} · {timeAgo(doc.created_at)}
            </span>
          </p>
          {doc.instructions && (
            <p className="text-xs text-muted-foreground">
              Instructions: <span className="italic">{doc.instructions}</span>
            </p>
          )}
        </header>

        {doc.published ? (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm">
            <CheckIcon className="size-4 text-emerald-600" aria-hidden />
            <span>Posted {timeAgo(doc.published.published_at)}.</span>
            <a
              href={doc.published.html_url}
              target="_blank"
              rel="noreferrer"
              className={cn(buttonVariants({ variant: "outline", size: "sm" }), "ml-auto")}
            >
              View on GitHub
              <ExternalLinkIcon aria-hidden />
            </a>
          </div>
        ) : (
          <Prechecks p={doc.prechecks} />
        )}

        <section aria-labelledby="comment-heading" className="space-y-2">
          <div className="flex items-baseline justify-between">
            <h2 id="comment-heading" className="text-sm font-semibold">
              Comment
            </h2>
            {!readOnly && <span className="text-xs text-muted-foreground">{words} words</span>}
          </div>
          {readOnly ? (
            <div className="rounded-lg border p-4">
              <Markdown>{body}</Markdown>
            </div>
          ) : (
            <MarkdownEditor
              label="Comment"
              value={body}
              onChange={(v) => {
                setBody(v);
                schedule(v);
              }}
              rows={14}
            />
          )}
        </section>
      </div>

      <div className="sticky bottom-0 z-10 border-t bg-background/90 backdrop-blur">
        <div className="mx-auto flex w-full max-w-3xl flex-wrap items-center gap-3 px-6 py-3">
          {readOnly ? (
            <span className="text-sm text-muted-foreground">Published drafts are locked. Regenerate to start a new one.</span>
          ) : (
            <span className="flex items-center gap-2 text-xs text-muted-foreground" aria-live="polite">
              <SaveIndicator state={saveState} />
            </span>
          )}
          <div className="ml-auto flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => setRegenerating(true)}>
              <RefreshCwIcon aria-hidden />
              Regenerate
            </Button>
            {!readOnly && (
              <Button size="sm" onClick={() => setConfirm(true)} disabled={!canPost}>
                <SendIcon aria-hidden />
                Post comment
              </Button>
            )}
          </div>
          {!readOnly && doc.account && account && !account.token_found && (
            <p className="w-full text-right text-xs text-destructive">
              @{doc.account} has no token ({account.expected_env_key}), so this can&apos;t be posted.
            </p>
          )}
          {!readOnly && !doc.account && (
            <p className="w-full text-right text-xs text-destructive">No GitHub account was set for this draft. Add one in Settings.</p>
          )}
        </div>
      </div>

      <Dialog open={confirm} onOpenChange={(o) => !posting && setConfirm(o)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Post this comment?</DialogTitle>
            <DialogDescription>
              It goes on {owner ? `${owner}/${repo}#${number}` : "the issue"} as @{doc.account}. After posting, this draft
              is locked.
            </DialogDescription>
          </DialogHeader>
          {doc.prechecks.warnings.length > 0 && (
            <ul className="space-y-1 text-sm text-amber-800 dark:text-amber-300">
              {doc.prechecks.warnings.map((w) => (
                <li key={w} className="flex items-start gap-2">
                  <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
                  {w}
                </li>
              ))}
            </ul>
          )}
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />} disabled={posting}>
              Cancel
            </DialogClose>
            <Button onClick={post} disabled={posting}>
              {posting ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <SendIcon aria-hidden />}
              {posting ? "Posting…" : "Post comment"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <RegenerateDialog id={doc.id} open={regenerating} onOpenChange={setRegenerating} />
    </div>
  );
}
