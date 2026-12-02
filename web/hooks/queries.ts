"use client";

import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryKey,
  type UseQueryOptions,
  type UseQueryResult,
} from "@tanstack/react-query";
import { toast } from "sonner";

import { useHydrated } from "@/hooks/use-hydrated";
import { api } from "@/lib/api";
import type { AppSettings, ItemStatus } from "@/lib/types";

export const keys = {
  accounts: ["accounts"] as const,
  settings: ["settings"] as const,
  health: ["health"] as const,
  reviews: (status?: ItemStatus) => ["reviews", status ?? "all"] as const,
  issues: (status?: ItemStatus) => ["issues", status ?? "all"] as const,
  runs: (kind: string) => ["runs", kind] as const,
};

const onError = (e: Error) => toast.error(e.message);

/**
 * useQuery that renders as "pending" until hydration is done. The server renders
 * without data; a part of the page that hydrates late could otherwise read data
 * another component already fetched and mismatch the server HTML.
 */
function useAppQuery<T>(options: UseQueryOptions<T, Error, T, QueryKey>): UseQueryResult<T, Error> {
  const hydrated = useHydrated();
  const q = useQuery(options);
  if (hydrated) return q;
  return { ...q, data: undefined, error: null, isPending: true, isFetching: false } as UseQueryResult<T, Error>;
}

// ── accounts ─────────────────────────────────────────────────────────────────

export function useAccounts(verify = false) {
  return useAppQuery({ queryKey: [...keys.accounts, verify], queryFn: () => api.accounts.list(verify) });
}

export function useAccountMutations() {
  const qc = useQueryClient();
  const refresh = () => {
    qc.invalidateQueries({ queryKey: keys.accounts });
    // the active account changes who runs are attributed to
    qc.invalidateQueries({ queryKey: keys.health });
  };
  return {
    add: useMutation({
      mutationFn: api.accounts.add,
      onSuccess: (a) => {
        refresh();
        if (!a.token_found) toast.warning(`Added @${a.username}, but ${a.expected_env_key} isn't set in .env`);
        else if (a.verify_error) toast.warning(a.verify_error);
        else toast.success(`Added @${a.username}`);
      },
      onError,
    }),
    remove: useMutation({ mutationFn: api.accounts.remove, onSuccess: refresh, onError }),
    setActive: useMutation({
      mutationFn: api.accounts.setActive,
      onSuccess: (a) => {
        refresh();
        toast.success(`Now acting as @${a.username}`);
      },
      onError,
    }),
  };
}

// ── settings ─────────────────────────────────────────────────────────────────

export function useSettings() {
  return useAppQuery({ queryKey: keys.settings, queryFn: api.settings.get });
}

export function useHealth() {
  return useAppQuery({ queryKey: keys.health, queryFn: api.settings.health });
}

export function useUpdateSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: Partial<AppSettings>) => api.settings.update(patch),
    onSuccess: (s) => {
      qc.setQueryData(keys.settings, s);
      qc.invalidateQueries({ queryKey: keys.health });
      toast.success("Settings saved");
    },
    onError,
  });
}

// ── history ──────────────────────────────────────────────────────────────────

export function useReviewHistory(status?: ItemStatus, enabled = true) {
  return useAppQuery({ queryKey: keys.reviews(status), queryFn: () => api.reviews.list({ status }), enabled });
}

export function useIssueHistory(status?: ItemStatus, enabled = true) {
  return useAppQuery({ queryKey: keys.issues(status), queryFn: () => api.issues.list({ status }), enabled });
}

export function useActiveRuns(kind: "review" | "issue") {
  return useAppQuery({
    queryKey: keys.runs(kind),
    queryFn: () => api.runs.list(kind, true),
    refetchInterval: (q) => (q.state.data?.length ? 2000 : 10000),
  });
}

// ── a single review ──────────────────────────────────────────────────────────

export function useReview(id: string) {
  return useAppQuery({ queryKey: ["review", id], queryFn: () => api.reviews.get(id) });
}

export function useReviewSnippets(id: string) {
  return useAppQuery({ queryKey: ["review", id, "snippets"], queryFn: () => api.reviews.snippets(id), staleTime: Infinity });
}

// ── a single issue comment ───────────────────────────────────────────────────

export function useIssueComment(id: string) {
  return useAppQuery({ queryKey: ["issue", id], queryFn: () => api.issues.get(id) });
}

// ── cloned repositories ──────────────────────────────────────────────────────

export function useProjects() {
  return useAppQuery({ queryKey: ["projects"], queryFn: api.projects.list });
}
