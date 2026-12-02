"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftIcon,
  CheckIcon,
  CircleAlertIcon,
  CloudIcon,
  ExternalLinkIcon,
  FileCodeIcon,
  LinkIcon,
  LoaderCircleIcon,
  RefreshCwIcon,
  SendIcon,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Markdown } from "@/components/markdown";
import { MarkdownEditor } from "@/components/markdown-editor";
import { EditorSkeleton } from "@/components/review/editor-skeleton";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useAccounts, useReview, useReviewSnippets } from "@/hooks/queries";
import { ApiError, api, type ReviewPatch, type SnippetLine } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import type { InlineComment, ReviewDocument, ReviewEvent, Severity } from "@/lib/types";
import { cn } from "@/lib/utils";

// ── constants ────────────────────────────────────────────────────────────────

const EVENTS: Record<ReviewEvent, string> = {
  COMMENT: "Comment",
  APPROVE: "Approve",
  REQUEST_CHANGES: "Request changes",
};

const SEVERITIES: Record<Severity, { label: string; className: string }> = {
  bug: { label: "Bug", className: "bg-destructive/10 text-destructive" },
  security: { label: "Security", className: "bg-fuchsia-500/12 text-fuchsia-700 dark:text-fuchsia-400" },
  performance: { label: "Performance", className: "bg-amber-500/12 text-amber-700 dark:text-amber-400" },
  style: { label: "Style", className: "bg-sky-500/12 text-sky-700 dark:text-sky-400" },
  nit: { label: "Nit", className: "bg-muted text-muted-foreground" },
  question: { label: "Question", className: "bg-indigo-500/12 text-indigo-700 dark:text-indigo-400" },
  praise: { label: "Praise", className: "bg-emerald-500/12 text-emerald-700 dark:text-emerald-400" },
};

// ── editable state ───────────────────────────────────────────────────────────

interface Draft {
  general_summary: string;
  suggested_event: ReviewEvent;
  files: { path: string; summary: string; comments: Pick<InlineComment, "id" | "body" | "included" | "severity">[] }[];
}

const toDraft = (doc: ReviewDocument): Draft => ({
  general_summary: doc.general.summary,
  suggested_event: doc.general.suggested_event,
  files: doc.files.map((f) => ({
    path: f.path,
    summary: f.summary,
    comments: f.comments.map(({ id, body, included, severity }) => ({ id, body, included, severity })),
  })),
});

const toPatch = (d: Draft): ReviewPatch => ({
  general_summary: d.general_summary,
  suggested_event: d.suggested_event,
  files: d.files.map((f) => ({ path: f.path, summary: f.summary, comments: f.comments })),
});

type SaveState = "saved" | "saving" | "error";

/** Debounced autosave. `flush` saves any pending edit right away (before sending). */
function useAutosave(id: string) {
  const [state, setState] = useState<SaveState>("saved");
  const latest = useRef<Draft | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const chain = useRef<Promise<void>>(Promise.resolve());

  const flush = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    const draft = latest.current;
    latest.current = null;
    if (draft) {
      chain.current = chain.current.then(async () => {
        try {
          await api.reviews.update(id, toPatch(draft));
          setState(latest.current ? "saving" : "saved");
        } catch (e) {
          setState("error");
          toast.error(`Couldn't save: ${(e as Error).message}`);
          throw e;
        }
      });
    }
    await chain.current;
  }, [id]);

  const schedule = useCallback(
    (draft: Draft) => {
      latest.current = draft;
      setState("saving");
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void flush().catch(() => {}), 700);
    },
    [flush],
  );

  // save anything pending when leaving the page
  useEffect(() => () => void flush().catch(() => {}), [flush]);

  return { state, schedule, flush };
}

// ── small pieces ─────────────────────────────────────────────────────────────

function lineLabel(c: Pick<InlineComment, "line" | "side" | "start_line">): string {
  const range = c.start_line != null && c.start_line !== c.line;
  const where = range ? `lines ${c.start_line}–${c.line}` : `line ${c.line}`;
  return c.side === "LEFT" ? `old ${where}` : where;
}

function SeverityBadge({ severity }: { severity: Severity }) {
  const s = SEVERITIES[severity];
  return (
    <Badge variant="secondary" className={s.className}>
      {s.label}
    </Badge>
  );
}

function Snippet({ lines, comment }: { lines: SnippetLine[]; comment: InlineComment }) {
  if (!lines.length) return null;
  const from = comment.start_line ?? comment.line;
  const hit = (l: SnippetLine) => {
    const n = comment.side === "LEFT" ? l.old : l.new;
    const sideOk = comment.side === "LEFT" ? l.kind !== "+" : l.kind !== "-";
    return sideOk && n != null && n >= from && n <= comment.line;
  };
  return (
    <div className="overflow-x-auto rounded-md border font-mono text-xs leading-5" aria-label="Diff context">
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((l, i) => (
            <tr
              key={i}
              className={cn(
                l.kind === "+" && "bg-emerald-500/8",
                l.kind === "-" && "bg-destructive/8",
                hit(l) && "shadow-[inset_3px_0_0_var(--color-primary)]",
              )}
            >
              <td className="w-10 pr-2 pl-3 text-right text-muted-foreground select-none">{l.old ?? ""}</td>
              <td className="w-10 px-2 text-right text-muted-foreground select-none">{l.new ?? ""}</td>
              <td className="w-4 text-center text-muted-foreground select-none">{l.kind}</td>
              <td className="pr-3 whitespace-pre">{l.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CommentCard({
  comment,
  draft,
  snippet,
  readOnly,
  onChange,
}: {
  comment: InlineComment;
  draft: Draft["files"][number]["comments"][number];
  snippet: SnippetLine[] | undefined;
  readOnly: boolean;
  onChange: (patch: Partial<Draft["files"][number]["comments"][number]>) => void;
}) {
  const included = draft.included;
  return (
    <div className={cn("space-y-2 rounded-lg border p-3 transition-opacity", !included && "opacity-55")}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs text-muted-foreground">{lineLabel(comment)}</span>
        {readOnly ? (
          <SeverityBadge severity={draft.severity} />
        ) : (
          <Select
            items={Object.fromEntries(Object.entries(SEVERITIES).map(([k, v]) => [k, v.label]))}
            value={draft.severity}
            onValueChange={(v) => v && onChange({ severity: v as Severity })}
          >
            <SelectTrigger size="sm" aria-label="Severity" className="h-6 text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(SEVERITIES).map(([value, s]) => (
                <SelectItem key={value} value={value}>
                  {s.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        {!readOnly && (
          <label className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
            {included ? "Included" : "Left out"}
            <Switch checked={included} onCheckedChange={(v) => onChange({ included: v })} aria-label="Include this comment" />
          </label>
        )}
        {readOnly && !included && <span className="ml-auto text-xs text-muted-foreground">Not posted</span>}
      </div>
      {snippet && <Snippet lines={snippet} comment={comment} />}
      {readOnly ? (
        <Markdown>{draft.body}</Markdown>
      ) : (
        <MarkdownEditor label={`Comment on ${lineLabel(comment)}`} value={draft.body} onChange={(body) => onChange({ body })} rows={4} />
      )}
    </div>
  );
}

// ── dialogs ──────────────────────────────────────────────────────────────────

function RegenerateDialog({ id, open, onOpenChange }: { id: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const router = useRouter();
  const qc = useQueryClient();
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const { run_id } = await api.reviews.regenerate(id, instructions.trim() || undefined);
      qc.invalidateQueries({ queryKey: ["runs"] });
      router.push(`/review?run=${run_id}`);
    } catch (e) {
      toast.error((e as Error).message);
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Regenerate this review</DialogTitle>
          <DialogDescription>
            The agent reviews the pull request again and creates a new draft. This draft stays as it is.
          </DialogDescription>
        </DialogHeader>
        <Textarea
          aria-label="Extra instructions"
          placeholder="Optional: what should it do differently? e.g. Be stricter about error handling."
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

// ── the editor ───────────────────────────────────────────────────────────────

export function ReviewEditorRoute({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ReviewEditor id={id} />;
}

function ReviewEditor({ id }: { id: string }) {
  const { data, error, isPending } = useReview(id);
  if (isPending) return <EditorSkeleton />;
  if (error || !data) {
    const missing = error instanceof ApiError && error.status === 404;
    return (
      <div className="mx-auto max-w-xl px-6 py-16 text-center">
        <p className="text-sm text-muted-foreground">{missing ? "This review draft doesn't exist." : error?.message}</p>
        <Link href="/review" className={cn(buttonVariants({ variant: "outline", size: "sm" }), "mt-4")}>
          <ArrowLeftIcon aria-hidden />
          Back to Review
        </Link>
      </div>
    );
  }
  // keyed on id + status so publishing re-seeds the (now read-only) view
  return <Editor key={`${data.document.id}:${data.document.status}`} doc={data.document} />;
}

function Editor({ doc }: { doc: ReviewDocument }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState(() => toDraft(doc));
  const { state: saveState, schedule, flush } = useAutosave(doc.id);
  const { data: snippets } = useReviewSnippets(doc.id);
  const { data: accounts } = useAccounts();
  const [confirmSend, setConfirmSend] = useState(false);
  const [sending, setSending] = useState(false);
  const [regenerating, setRegenerating] = useState(false);

  const readOnly = doc.status === "published";
  const pr = doc.pr;
  const ownPr = !!pr.author && !!doc.account && pr.author.toLowerCase() === doc.account.toLowerCase();
  const event: ReviewEvent = ownPr ? "COMMENT" : draft.suggested_event;
  const account = accounts?.find((a) => a.username === doc.account);
  const canPost = !!doc.account && account?.token_found !== false;

  const total = draft.files.reduce((n, f) => n + f.comments.length, 0);
  const included = draft.files.reduce((n, f) => n + f.comments.filter((c) => c.included).length, 0);

  const update = (fn: (d: Draft) => Draft) => {
    setDraft((d) => {
      const next = fn(d);
      schedule(next);
      return next;
    });
  };
  const updateFile = (path: string, fn: (f: Draft["files"][number]) => Draft["files"][number]) =>
    update((d) => ({ ...d, files: d.files.map((f) => (f.path === path ? fn(f) : f)) }));
  const updateComment = (path: string, cid: string, patch: Partial<Draft["files"][number]["comments"][number]>) =>
    updateFile(path, (f) => ({ ...f, comments: f.comments.map((c) => (c.id === cid ? { ...c, ...patch } : c)) }));

  const send = async () => {
    setSending(true);
    try {
      await flush();
      const res = await api.reviews.publish(doc.id, event);
      setConfirmSend(false);
      toast.success("Review posted to GitHub", {
        description:
          `${res.inline_comments} inline comment${res.inline_comments === 1 ? "" : "s"}` +
          (res.moved_to_body ? `, ${res.moved_to_body} moved into the summary` : "") +
          (res.stale ? ". The PR has new commits since this review." : ""),
        action: { label: "View", onClick: () => window.open(res.url, "_blank", "noreferrer") },
      });
      await qc.invalidateQueries({ queryKey: ["review", doc.id] });
      qc.invalidateQueries({ queryKey: ["reviews"] });
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex min-h-full flex-col">
      <div className="mx-auto w-full max-w-4xl flex-1 space-y-6 px-6 pt-8 pb-28">
        {/* header */}
        <header className="space-y-2">
          <div className="flex items-start gap-3">
            <h1 className="min-w-0 flex-1 text-xl font-semibold tracking-tight">{pr.title || `Pull request #${pr.number}`}</h1>
            <StatusBadge status={doc.status} />
          </div>
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
            <a href={pr.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:text-foreground hover:underline">
              {pr.owner}/{pr.repo}#{pr.number}
              <ExternalLinkIcon className="size-3.5" aria-hidden />
            </a>
            {pr.author && <span>by @{pr.author}</span>}
            <span className="font-mono text-xs">
              {pr.base_ref} ← {pr.head_ref}
            </span>
            <span className="font-mono text-xs" title={pr.head_sha}>
              {pr.head_sha.slice(0, 7)}
            </span>
            <span>
              {doc.agent ? `${doc.agent.mode}:${doc.agent.name}` : "agent"} · {timeAgo(doc.created_at)}
            </span>
          </p>
          {pr.linked_issues.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <LinkIcon className="size-3.5 text-muted-foreground" aria-label="Linked issues" />
              {pr.linked_issues.map((i) => (
                <a
                  key={i.url}
                  href={i.url}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-md border px-2 py-0.5 hover:bg-muted"
                >
                  #{i.number} {i.title}
                </a>
              ))}
            </div>
          )}
          {doc.instructions && (
            <p className="text-xs text-muted-foreground">
              Instructions: <span className="italic">{doc.instructions}</span>
            </p>
          )}
        </header>

        {doc.published && (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm">
            <CheckIcon className="size-4 text-emerald-600" aria-hidden />
            <span>
              Posted as <strong>{EVENTS[doc.published.event]}</strong> {timeAgo(doc.published.published_at)} with{" "}
              {doc.published.comment_count} inline comment{doc.published.comment_count === 1 ? "" : "s"}.
            </span>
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
        )}

        {/* general review */}
        <section aria-labelledby="general-heading" className="space-y-2">
          <h2 id="general-heading" className="text-sm font-semibold">
            General review
          </h2>
          {readOnly ? (
            <div className="rounded-lg border p-4">
              <Markdown>{draft.general_summary}</Markdown>
            </div>
          ) : (
            <MarkdownEditor
              label="General review"
              value={draft.general_summary}
              onChange={(general_summary) => update((d) => ({ ...d, general_summary }))}
              rows={10}
            />
          )}
        </section>

        {/* files */}
        <section aria-labelledby="files-heading" className="space-y-4">
          <h2 id="files-heading" className="text-sm font-semibold">
            Files <span className="font-normal text-muted-foreground">({doc.files.length})</span>
          </h2>
          {doc.files.length === 0 && (
            <p className="text-sm text-muted-foreground">No file-specific comments. Everything is in the general review.</p>
          )}
          {doc.files.map((file) => {
            const fd = draft.files.find((f) => f.path === file.path)!;
            return (
              <article key={file.path} className="space-y-3 rounded-xl border bg-card p-4">
                <h3 className="flex items-center gap-2 font-mono text-sm">
                  <FileCodeIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                  <span className="truncate">{file.path}</span>
                  <span className="ml-auto shrink-0 font-sans text-xs text-muted-foreground">
                    {file.comments.length} comment{file.comments.length === 1 ? "" : "s"}
                  </span>
                </h3>
                {readOnly ? (
                  fd.summary && <p className="text-sm text-muted-foreground">{fd.summary}</p>
                ) : (
                  <Textarea
                    aria-label={`Note on ${file.path}`}
                    value={fd.summary}
                    onChange={(e) => updateFile(file.path, (f) => ({ ...f, summary: e.target.value }))}
                    rows={2}
                    placeholder="Optional note about this file (added to the general review)"
                    className="text-sm"
                  />
                )}
                {file.comments.map((c) => (
                  <CommentCard
                    key={c.id}
                    comment={c}
                    draft={fd.comments.find((x) => x.id === c.id)!}
                    snippet={snippets?.snippets[c.id]}
                    readOnly={readOnly}
                    onChange={(patch) => updateComment(file.path, c.id, patch)}
                  />
                ))}
              </article>
            );
          })}
        </section>

        {doc.unanchored.length > 0 && (
          <section aria-labelledby="outside-heading" className="space-y-2 rounded-xl border border-dashed p-4">
            <h2 id="outside-heading" className="text-sm font-semibold">
              Comments on lines outside the diff
            </h2>
            <p className="text-xs text-muted-foreground">
              GitHub can only place inline comments on changed lines, so these go into the general review.
            </p>
            <ul className="space-y-2">
              {doc.unanchored.map((u, i) => (
                <li key={i} className="text-sm">
                  <span className="font-mono text-xs text-muted-foreground">
                    {u.path}
                    {u.line ? `:${u.line}` : ""}
                  </span>
                  <Markdown>{u.body}</Markdown>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>

      {/* action bar */}
      <div className="sticky bottom-0 z-10 border-t bg-background/90 backdrop-blur">
        <div className="mx-auto flex w-full max-w-4xl flex-wrap items-center gap-3 px-6 py-3">
          {readOnly ? (
            <span className="text-sm text-muted-foreground">Published drafts are locked. Regenerate to start a new one.</span>
          ) : (
            <span className="flex items-center gap-2 text-xs text-muted-foreground" aria-live="polite">
              {saveState === "saving" ? (
                <>
                  <LoaderCircleIcon className="size-3.5 animate-spin" aria-hidden /> Saving…
                </>
              ) : saveState === "error" ? (
                <>
                  <CircleAlertIcon className="size-3.5 text-destructive" aria-hidden /> Not saved
                </>
              ) : (
                <>
                  <CloudIcon className="size-3.5" aria-hidden /> Saved
                </>
              )}
              <span aria-hidden>·</span>
              {included} of {total} inline comments included
            </span>
          )}

          <div className="ml-auto flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => setRegenerating(true)}>
              <RefreshCwIcon aria-hidden />
              Regenerate
            </Button>
            {!readOnly && (
              <>
                <Select
                  items={EVENTS}
                  value={event}
                  onValueChange={(v) => v && update((d) => ({ ...d, suggested_event: v as ReviewEvent }))}
                >
                  <SelectTrigger size="sm" aria-label="Review type" className="w-40">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {(Object.keys(EVENTS) as ReviewEvent[]).map((e) => (
                      <SelectItem key={e} value={e} disabled={ownPr && e !== "COMMENT"}>
                        {EVENTS[e]}
                        {ownPr && e !== "COMMENT" && <span className="text-xs text-muted-foreground"> (not on your own PR)</span>}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Button size="sm" onClick={() => setConfirmSend(true)} disabled={!canPost}>
                  <SendIcon aria-hidden />
                  Send to GitHub
                </Button>
              </>
            )}
          </div>
          {!readOnly && !canPost && (
            <p className="w-full text-right text-xs text-destructive">
              {doc.account
                ? `@${doc.account} has no token (${account?.expected_env_key}), so this can't be posted.`
                : "No GitHub account was set for this review. Add one in Settings."}
            </p>
          )}
        </div>
      </div>

      <Dialog open={confirmSend} onOpenChange={(o) => !sending && setConfirmSend(o)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Post this review to GitHub?</DialogTitle>
            <DialogDescription>
              It goes to {pr.owner}/{pr.repo}#{pr.number} as one review from @{doc.account}. After posting, this draft
              is locked.
            </DialogDescription>
          </DialogHeader>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-muted-foreground">Type</dt>
            <dd className="font-medium">{EVENTS[event]}</dd>
            <dt className="text-muted-foreground">Inline comments</dt>
            <dd>
              {included}
              {total - included > 0 && <span className="text-muted-foreground"> ({total - included} left out)</span>}
            </dd>
            {doc.unanchored.length > 0 && (
              <>
                <dt className="text-muted-foreground">In the summary</dt>
                <dd>{doc.unanchored.length} comment(s) on lines outside the diff</dd>
              </>
            )}
          </dl>
          {event !== "COMMENT" && !draft.general_summary.trim() && (
            <p className="text-sm text-destructive">{EVENTS[event]} needs a general review.</p>
          )}
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />} disabled={sending}>
              Cancel
            </DialogClose>
            <Button onClick={send} disabled={sending || (event !== "COMMENT" && !draft.general_summary.trim())}>
              {sending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <SendIcon aria-hidden />}
              {sending ? "Posting…" : "Post review"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <RegenerateDialog id={doc.id} open={regenerating} onOpenChange={setRegenerating} />
    </div>
  );
}
