"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  CircleAlertIcon,
  CircleCheckIcon,
  CircleDashedIcon,
  CircleXIcon,
  LoaderCircleIcon,
  SquareIcon,
  TriangleAlertIcon,
  WrenchIcon,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useRunEvents } from "@/hooks/use-run-events";
import { api } from "@/lib/api";
import type { RunEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

type StepState = "running" | "done" | "failed";
interface Step {
  id: string;
  label: string;
  state: StepState;
  note?: string;
}

type LogItem =
  | { kind: "text"; key: string; text: string }
  | { kind: "thought"; key: string; text: string }
  | { kind: "notice"; key: string; text: string }
  | { kind: "tool"; key: string; name: string; detail: string; ok: boolean | null; preview?: string }
  | { kind: "plan"; key: string; entries: { content: string; status: string }[] };

function shortArgs(args: unknown): string {
  if (!args || typeof args !== "object") return "";
  const a = args as Record<string, unknown>;
  for (const k of ["path", "file_path", "pattern", "project", "pr_url", "issue_url"]) {
    if (typeof a[k] === "string") return String(a[k]).replace("https://github.com/", "");
  }
  return "";
}

/** Derive the step checklist and the activity log from the raw event stream. */
function summarize(events: RunEvent[]) {
  const steps = new Map<string, Step>();
  const log: LogItem[] = [];
  const tools = new Map<string, Extract<LogItem, { kind: "tool" }>>();
  let warnings: string[] = [];

  for (const ev of events) {
    const d = ev.data as Record<string, unknown>;
    const key = String(ev.id);
    switch (ev.type) {
      case "step.started":
        steps.set(String(d.step), { id: String(d.step), label: String(d.label), state: "running" });
        break;
      case "step.completed":
      case "step.failed": {
        const s = steps.get(String(d.step));
        if (s) {
          s.state = ev.type === "step.completed" ? "done" : "failed";
          s.note = typeof d.error === "string" ? d.error : typeof d.note === "string" ? d.note : undefined;
        }
        break;
      }
      case "precheck":
        warnings = (d.warnings as string[]) ?? [];
        break;
      case "agent.message":
      case "agent.thought": {
        const kind = ev.type === "agent.message" ? "text" : "thought";
        const last = log.at(-1);
        if (last && last.kind === kind) last.text += String(d.text);
        else log.push({ kind, key, text: String(d.text) });
        break;
      }
      case "notice":
        log.push({ kind: "notice", key, text: String(d.text) });
        break;
      case "agent.plan":
        log.push({ kind: "plan", key, entries: (d.entries as { content: string; status: string }[]) ?? [] });
        break;
      case "tool.call": {
        const item = { kind: "tool" as const, key, name: String(d.name ?? "tool"), detail: shortArgs(d.args), ok: null };
        tools.set(String(d.id), item);
        log.push(item);
        break;
      }
      case "tool.result": {
        const item = tools.get(String(d.id));
        if (item) {
          item.ok = Boolean(d.ok);
          item.preview = typeof d.preview === "string" ? d.preview : undefined;
        }
        break;
      }
    }
  }
  return { steps: [...steps.values()], log, warnings };
}

function StepIcon({ state }: { state: StepState }) {
  if (state === "running") return <LoaderCircleIcon className="size-4 animate-spin text-primary" aria-label="In progress" />;
  if (state === "done") return <CircleCheckIcon className="size-4 text-emerald-600" aria-label="Done" />;
  return <CircleXIcon className="size-4 text-destructive" aria-label="Failed" />;
}

function ActivityLog({ items, live }: { items: LogItem[]; live: boolean }) {
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);

  useEffect(() => {
    if (live && stick.current) end.current?.scrollIntoView({ block: "nearest" });
  }, [items, live]);

  if (!items.length) return null;
  return (
    <div
      ref={box}
      onScroll={(e) => {
        const el = e.currentTarget;
        stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
      }}
      className="max-h-[45vh] space-y-2 overflow-y-auto rounded-lg border bg-muted/30 p-3 text-sm"
      aria-live="polite"
      aria-label="Agent activity"
    >
      {items.map((item) => {
        switch (item.kind) {
          case "text":
            return (
              <p key={item.key} className="whitespace-pre-wrap">
                {item.text.trim()}
              </p>
            );
          case "thought":
            return (
              <p key={item.key} className="whitespace-pre-wrap text-xs text-muted-foreground italic">
                {item.text.trim()}
              </p>
            );
          case "notice":
            return (
              <p key={item.key} className="flex items-start gap-1.5 text-xs text-amber-700 dark:text-amber-400">
                <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                {item.text}
              </p>
            );
          case "plan":
            return (
              <ul key={item.key} className="space-y-0.5 text-xs text-muted-foreground">
                {item.entries.map((e, i) => (
                  <li key={i} className="flex items-center gap-1.5">
                    {e.status === "completed" ? (
                      <CircleCheckIcon className="size-3 text-emerald-600" aria-hidden />
                    ) : (
                      <CircleDashedIcon className="size-3" aria-hidden />
                    )}
                    {e.content}
                  </li>
                ))}
              </ul>
            );
          case "tool":
            return (
              <div key={item.key} className="flex items-center gap-2 font-mono text-xs">
                <WrenchIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
                <span className="font-medium">{item.name.replace(/^mcp__auto-reviewer__/, "")}</span>
                {item.detail && <span className="truncate text-muted-foreground">{item.detail}</span>}
                <span className="ml-auto shrink-0">
                  {item.ok === null ? (
                    <LoaderCircleIcon className="size-3.5 animate-spin text-muted-foreground" aria-label="Running" />
                  ) : item.ok ? (
                    <CircleCheckIcon className="size-3.5 text-emerald-600" aria-label="Succeeded" />
                  ) : (
                    <span title={item.preview} className="text-destructive">
                      failed
                    </span>
                  )}
                </span>
              </div>
            );
        }
      })}
      <div ref={end} />
    </div>
  );
}

interface Props {
  runId: string;
  /** Where a finished run's draft lives, e.g. id => `/review/${id}`. */
  resultHref: (id: string) => string;
  onReset: () => void;
}

/** Live view of a run: steps, warnings, agent activity, cancel. Opens the draft when done. */
export function RunProgress({ runId, resultHref, onReset }: Props) {
  const router = useRouter();
  const qc = useQueryClient();
  const { events, status, outcome } = useRunEvents(runId);
  const { steps, log, warnings } = useMemo(() => summarize(events), [events]);
  const [cancelling, setCancelling] = useState(false);
  const started = events.find((e) => e.type === "run.started");
  const url = typeof started?.data.url === "string" ? started.data.url : "";

  useEffect(() => {
    if (!outcome) return;
    qc.invalidateQueries({ queryKey: ["runs"] });
    qc.invalidateQueries({ queryKey: ["reviews"] });
    qc.invalidateQueries({ queryKey: ["issues"] });
    if (outcome.type === "run.completed" && typeof outcome.data.id === "string") {
      router.replace(resultHref(outcome.data.id));
    }
  }, [outcome, qc, router, resultHref]);

  const cancel = async () => {
    setCancelling(true);
    try {
      await api.runs.cancel(runId);
    } catch (e) {
      toast.error((e as Error).message);
      setCancelling(false);
    }
  };

  const running = !outcome && status !== "error";

  return (
    <div className="mx-auto w-full max-w-3xl px-6 py-10">
      <div className="mb-6 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-lg font-semibold tracking-tight">
            {outcome?.type === "run.failed"
              ? "The run failed"
              : outcome?.type === "run.cancelled"
                ? "Cancelled"
                : outcome?.type === "run.completed"
                  ? "Done, opening the draft…"
                  : "Working on it…"}
          </h1>
          {url && (
            <a href={url} target="_blank" rel="noreferrer" className="block truncate text-sm text-muted-foreground hover:underline">
              {url.replace("https://github.com/", "")}
            </a>
          )}
        </div>
        {running ? (
          <Button variant="outline" size="sm" onClick={cancel} disabled={cancelling}>
            <SquareIcon aria-hidden />
            {cancelling ? "Cancelling…" : "Cancel"}
          </Button>
        ) : (
          <Button variant="outline" size="sm" onClick={onReset}>
            Start another
          </Button>
        )}
      </div>

      {status === "error" && (
        <p className="mb-4 flex items-center gap-2 rounded-lg bg-destructive/10 p-3 text-sm text-destructive">
          <CircleAlertIcon className="size-4" aria-hidden />
          Lost the connection to this run. It may have finished more than an hour ago, or the backend restarted.
        </p>
      )}

      <ol className="mb-6 space-y-2" aria-label="Steps">
        {steps.map((s) => (
          <li key={s.id} className="flex items-start gap-2.5 text-sm">
            <span className="mt-0.5">
              <StepIcon state={s.state} />
            </span>
            <span className="min-w-0">
              <span className={cn(s.state === "running" && "font-medium")}>{s.label}</span>
              {s.note && (
                <span className={cn("block text-xs", s.state === "failed" ? "text-destructive" : "text-muted-foreground")}>
                  {s.note}
                </span>
              )}
            </span>
          </li>
        ))}
        {!steps.length && running && (
          <li className="flex items-center gap-2.5 text-sm text-muted-foreground">
            <LoaderCircleIcon className="size-4 animate-spin" aria-hidden />
            Starting…
          </li>
        )}
      </ol>

      {warnings.length > 0 && (
        <ul className="mb-6 space-y-1 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-800 dark:text-amber-300">
          {warnings.map((w) => (
            <li key={w} className="flex items-start gap-2">
              <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
              {w}
            </li>
          ))}
        </ul>
      )}

      {outcome?.type === "run.failed" && (
        <p className="mb-6 rounded-lg bg-destructive/10 p-3 text-sm whitespace-pre-wrap text-destructive">
          {String(outcome.data.error ?? "Unknown error")}
        </p>
      )}

      <ActivityLog items={log} live={running} />
    </div>
  );
}
