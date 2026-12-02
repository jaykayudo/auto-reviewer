"use client";

import { useMutation } from "@tanstack/react-query";
import { CircleCheckIcon, CircleXIcon, FlaskConicalIcon, LoaderCircleIcon, RefreshCwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAccounts, useHealth } from "@/hooks/queries";
import { api } from "@/lib/api";
import type { AgentTestResult } from "@/lib/types";

function Check({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  const Icon = ok ? CircleCheckIcon : CircleXIcon;
  return (
    <li className="flex items-start gap-2 text-sm">
      <Icon className={ok ? "mt-0.5 size-4 shrink-0 text-emerald-600" : "mt-0.5 size-4 shrink-0 text-destructive"} aria-hidden />
      <span>{children}</span>
    </li>
  );
}

function TestResult({ result }: { result: AgentTestResult }) {
  return (
    <div
      role="status"
      className={
        result.ok
          ? "rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm"
          : "rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-sm"
      }
    >
      <p className="flex items-start gap-2 font-medium">
        {result.ok ? (
          <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-emerald-600" aria-hidden />
        ) : (
          <CircleXIcon className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
        )}
        <span className="whitespace-pre-wrap">{result.summary}</span>
      </p>
      {result.details.length > 0 && (
        <ul className="mt-1.5 space-y-0.5 pl-6 text-xs text-muted-foreground">
          {result.details.map((d) => (
            <li key={d}>{d}</li>
          ))}
        </ul>
      )}
      <p className="mt-1.5 pl-6 text-xs text-muted-foreground">{(result.duration_ms / 1000).toFixed(1)}s</p>
    </div>
  );
}

export function HealthCard() {
  const { data: health, error, refetch, isFetching } = useHealth();
  const test = useMutation({ mutationFn: api.settings.testAgent });
  const { data: accounts } = useAccounts();
  const active = accounts?.find((a) => a.active);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Readiness
          {health && (
            <span
              className={
                health.ready
                  ? "rounded-full bg-emerald-500/12 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-400"
                  : "rounded-full bg-destructive/10 px-2 py-0.5 text-xs font-medium text-destructive"
              }
            >
              {health.ready ? "Ready" : "Not ready"}
            </span>
          )}
        </CardTitle>
        <CardDescription>What a review needs before it can start.</CardDescription>
        <CardAction>
          <Button variant="ghost" size="icon-sm" aria-label="Check again" onClick={() => refetch()} disabled={isFetching}>
            <RefreshCwIcon className={isFetching ? "animate-spin" : undefined} />
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        {error && <p className="text-sm text-destructive">{error.message}</p>}
        {health && (
          <ul className="space-y-2">
            {health.mode === "acp" ? (
              <Check ok={health.acp.available}>
                {health.acp.available ? (
                  <>
                    Agent command found:{" "}
                    <code className="rounded bg-muted px-1 text-xs">{health.acp.command?.join(" ")}</code>. The agent
                    must also be logged in with its own CLI.
                  </>
                ) : (
                  (health.acp.error ?? "Agent command not available")
                )}
              </Check>
            ) : (
              <Check ok={health.api.key_found}>
                {health.api.key_found ? (
                  <>
                    <code className="rounded bg-muted px-1 text-xs">{health.api.env_key}</code> is set; model{" "}
                    <code className="rounded bg-muted px-1 text-xs">{health.api.model}</code>
                  </>
                ) : (
                  <>
                    Set <code className="rounded bg-muted px-1 text-xs">{health.api.env_key}</code> in .env
                  </>
                )}
              </Check>
            )}
            <Check ok={!!active?.token_found}>
              {active
                ? active.token_found
                  ? `Posting to GitHub as @${active.username}`
                  : `@${active.username} has no token (${active.expected_env_key}); public repos can still be reviewed, but nothing can be posted`
                : "No GitHub account yet; public repos can be reviewed, but nothing can be posted"}
            </Check>
          </ul>
        )}

        <div className="mt-4 space-y-2 border-t pt-4">
          <Button variant="outline" size="sm" onClick={() => test.mutate()} disabled={test.isPending || !health}>
            {test.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <FlaskConicalIcon aria-hidden />}
            {test.isPending ? "Testing…" : "Test agent"}
          </Button>
          <p className="text-xs text-muted-foreground">
            {health?.mode === "api"
              ? "Sends one tiny request to the model (a few tokens)."
              : "Starts the agent and opens a session; nothing is sent to the model. The first run can take a minute while npx downloads it."}
          </p>
          {test.error && <p className="text-sm text-destructive">{test.error.message}</p>}
          {test.data && <TestResult result={test.data} />}
        </div>
      </CardContent>
    </Card>
  );
}
