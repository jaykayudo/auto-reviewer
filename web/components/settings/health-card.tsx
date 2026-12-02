"use client";

import { CircleCheckIcon, CircleXIcon, RefreshCwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAccounts, useHealth } from "@/hooks/queries";

function Check({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  const Icon = ok ? CircleCheckIcon : CircleXIcon;
  return (
    <li className="flex items-start gap-2 text-sm">
      <Icon className={ok ? "mt-0.5 size-4 shrink-0 text-emerald-600" : "mt-0.5 size-4 shrink-0 text-destructive"} aria-hidden />
      <span>{children}</span>
    </li>
  );
}

export function HealthCard() {
  const { data: health, error, refetch, isFetching } = useHealth();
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
      </CardContent>
    </Card>
  );
}
