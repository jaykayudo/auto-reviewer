"use client";

import { CircleAlertIcon, CircleCheckIcon, KeyRoundIcon, PlusIcon, RefreshCwIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useAccountMutations, useAccounts } from "@/hooks/queries";
import type { AccountStatus } from "@/lib/types";

function TokenStatus({ account, verified }: { account: AccountStatus; verified: boolean }) {
  if (!account.token_found) {
    return (
      <p className="flex items-center gap-1.5 text-xs text-destructive">
        <CircleAlertIcon className="size-3.5" aria-hidden />
        No token. Set <code className="rounded bg-destructive/10 px-1">{account.expected_env_key}</code> in .env
      </p>
    );
  }
  if (verified && account.verify_error) {
    return (
      <p className="flex items-center gap-1.5 text-xs text-destructive">
        <CircleAlertIcon className="size-3.5" aria-hidden />
        {account.verify_error}
      </p>
    );
  }
  return (
    <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
      {verified && account.verified_login ? (
        <CircleCheckIcon className="size-3.5 text-emerald-600" aria-hidden />
      ) : (
        <KeyRoundIcon className="size-3.5" aria-hidden />
      )}
      Token from <code className="rounded bg-muted px-1">{account.env_key_used}</code>
      {verified && account.verified_login && <> · verified as @{account.verified_login}</>}
    </p>
  );
}

export function AccountsCard() {
  const [verify, setVerify] = useState(false);
  const { data: accounts, isPending, error, refetch, isFetching } = useAccounts(verify);
  const { add, remove, setActive } = useAccountMutations();
  const [username, setUsername] = useState("");
  const [removing, setRemoving] = useState<string | null>(null);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const name = username.trim().replace(/^@/, "");
    if (!name) return;
    add.mutate(name, { onSuccess: () => setUsername("") });
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>GitHub accounts</CardTitle>
        <CardDescription>
          Reviews and comments are posted as the active account. Each token is read from{" "}
          <code className="rounded bg-muted px-1">{"{username}_API_KEY"}</code> in the project&apos;s .env file and is
          never shown here.
        </CardDescription>
        <CardAction>
          <Button
            variant="outline"
            size="sm"
            onClick={() => (verify ? refetch() : setVerify(true))}
            disabled={isFetching || !accounts?.length}
          >
            <RefreshCwIcon className={isFetching && verify ? "animate-spin" : undefined} aria-hidden />
            Verify tokens
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-4">
        {error && <p className="text-sm text-destructive">{error.message}</p>}
        {isPending && <div className="h-14 animate-pulse rounded-lg bg-muted" />}
        {accounts?.length === 0 && (
          <p className="text-sm text-muted-foreground">No accounts yet. Add your GitHub username below.</p>
        )}
        {!!accounts?.length && (
        <ul className="divide-y rounded-lg border">
          {accounts.map((a) => (
            <li key={a.username} className="flex items-center gap-3 px-3 py-3">
              <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted text-sm font-medium uppercase">
                {a.username[0]}
              </div>
              <div className="min-w-0 flex-1">
                <p className="flex items-center gap-2 text-sm font-medium">
                  @{a.username}
                  {a.active && <Badge variant="secondary">Active</Badge>}
                </p>
                <TokenStatus account={a} verified={verify} />
              </div>
              {!a.active && (
                <Button variant="ghost" size="sm" onClick={() => setActive.mutate(a.username)}>
                  Make active
                </Button>
              )}
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Remove @${a.username}`}
                onClick={() => setRemoving(a.username)}
              >
                <Trash2Icon />
              </Button>
            </li>
          ))}
        </ul>
        )}

        <form onSubmit={submit} className="flex gap-2">
          <label htmlFor="add-account" className="sr-only">
            GitHub username
          </label>
          <Input
            id="add-account"
            placeholder="GitHub username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            className="max-w-xs"
          />
          <Button type="submit" disabled={!username.trim() || add.isPending}>
            <PlusIcon aria-hidden />
            Add account
          </Button>
        </form>
      </CardContent>

      <Dialog open={removing !== null} onOpenChange={(open) => !open && setRemoving(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Remove @{removing}?</DialogTitle>
            <DialogDescription>
              The account is removed from this app only. Its token stays in .env, and drafts made with it remain in
              your history.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
            <Button
              variant="destructive"
              onClick={() =>
                removing && remove.mutate(removing, { onSettled: () => setRemoving(null) })
              }
            >
              Remove
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
