"use client";

import { BotIcon, KeyRoundIcon, ShieldCheckIcon, TerminalIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useSettings, useUpdateSettings } from "@/hooks/queries";
import type { AcpAgent, AgentMode, ApiProvider, AppSettings } from "@/lib/types";
import { cn } from "@/lib/utils";

const ACP_AGENTS: Record<AcpAgent, string> = {
  "claude-code": "Claude Code",
  codex: "Codex",
  gemini: "Gemini CLI",
  custom: "Custom command",
};

const PROVIDERS: Record<ApiProvider, { label: string; env: string; placeholder: string }> = {
  anthropic: { label: "Anthropic", env: "ANTHROPIC_API_KEY", placeholder: "claude-sonnet-5-5" },
  openai: { label: "OpenAI", env: "OPENAI_API_KEY", placeholder: "gpt-…" },
  openrouter: { label: "OpenRouter", env: "OPENROUTER_API_KEY", placeholder: "anthropic/claude-sonnet-5-5" },
  google: { label: "Google Gemini", env: "GEMINI_API_KEY", placeholder: "gemini-…" },
};

type AgentForm = Pick<AppSettings, "agent_mode" | "acp_agent" | "acp_custom_command" | "api_provider" | "api_model">;

const pick = (s: AppSettings): AgentForm => ({
  agent_mode: s.agent_mode,
  acp_agent: s.acp_agent,
  acp_custom_command: s.acp_custom_command,
  api_provider: s.api_provider,
  api_model: s.api_model,
});

function ModeOption({
  mode,
  current,
  onSelect,
  icon: Icon,
  title,
  text,
}: {
  mode: AgentMode;
  current: AgentMode;
  onSelect: (m: AgentMode) => void;
  icon: typeof BotIcon;
  title: string;
  text: string;
}) {
  const selected = mode === current;
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={() => onSelect(mode)}
      className={cn(
        "flex flex-1 items-start gap-3 rounded-lg border p-3 text-left transition-colors hover:bg-muted/50",
        selected && "border-primary bg-primary/5 ring-1 ring-primary",
      )}
    >
      <Icon className={cn("mt-0.5 size-5 shrink-0", selected ? "text-primary" : "text-muted-foreground")} aria-hidden />
      <span>
        <span className="block text-sm font-medium">{title}</span>
        <span className="block text-xs text-muted-foreground">{text}</span>
      </span>
    </button>
  );
}

function AgentForm({ saved }: { saved: AgentForm }) {
  const [form, setForm] = useState(saved);
  const update = useUpdateSettings();
  const set = <K extends keyof AgentForm>(k: K, v: AgentForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = JSON.stringify(form) !== JSON.stringify(saved);
  const provider = PROVIDERS[form.api_provider];

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        update.mutate(form);
      }}
    >
      <CardContent className="space-y-5">
        <div role="radiogroup" aria-label="Agent mode" className="flex flex-col gap-2 sm:flex-row">
          <ModeOption
            mode="acp"
            current={form.agent_mode}
            onSelect={(m) => set("agent_mode", m)}
            icon={TerminalIcon}
            title="Coding agent (ACP)"
            text="Claude Code, Codex or Gemini CLI with their own login. No API key needed."
          />
          <ModeOption
            mode="api"
            current={form.agent_mode}
            onSelect={(m) => set("agent_mode", m)}
            icon={KeyRoundIcon}
            title="API key"
            text="Call a model provider directly with a key from .env."
          />
        </div>

        {form.agent_mode === "acp" ? (
          <div className="space-y-3">
            <div className="grid gap-1.5">
              <label className="text-sm font-medium" id="acp-agent-label">
                Coding agent
              </label>
              <Select
                items={ACP_AGENTS}
                value={form.acp_agent}
                onValueChange={(v) => v && set("acp_agent", v as AcpAgent)}
              >
                <SelectTrigger className="w-64" aria-labelledby="acp-agent-label">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(ACP_AGENTS).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            {form.acp_agent === "custom" && (
              <div className="grid gap-1.5">
                <label htmlFor="acp-custom" className="text-sm font-medium">
                  Command
                </label>
                <Input
                  id="acp-custom"
                  value={form.acp_custom_command ?? ""}
                  onChange={(e) => set("acp_custom_command", e.target.value || null)}
                  placeholder="npx -y some-acp-agent"
                  spellCheck={false}
                  className="font-mono text-xs"
                />
              </div>
            )}
            <p className="flex items-start gap-2 rounded-lg bg-muted/60 p-3 text-xs text-muted-foreground">
              <ShieldCheckIcon className="mt-0.5 size-4 shrink-0 text-emerald-600" aria-hidden />
              <span>
                Agents only read code. Their tools for running commands, editing files and fetching the web are
                switched off, and any attempt to run something stops the review.
                {form.acp_agent === "custom" &&
                  " A custom agent can't be configured this way, so only the refusal and the stop apply."}
              </span>
            </p>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <label className="text-sm font-medium" id="provider-label">
                Provider
              </label>
              <Select
                items={Object.fromEntries(Object.entries(PROVIDERS).map(([k, v]) => [k, v.label]))}
                value={form.api_provider}
                onValueChange={(v) => v && set("api_provider", v as ApiProvider)}
              >
                <SelectTrigger className="w-full" aria-labelledby="provider-label">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(PROVIDERS).map(([value, p]) => (
                    <SelectItem key={value} value={value}>
                      {p.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <label htmlFor="api-model" className="text-sm font-medium">
                Model
              </label>
              <Input
                id="api-model"
                value={form.api_model}
                onChange={(e) => set("api_model", e.target.value)}
                placeholder={provider.placeholder}
                spellCheck={false}
                className="font-mono text-xs"
              />
            </div>
            <p className="text-xs text-muted-foreground sm:col-span-2">
              Key: <code className="rounded bg-muted px-1">{provider.env}</code> in the project&apos;s .env file.
            </p>
          </div>
        )}
      </CardContent>
      <CardFooter className="mt-5 justify-end gap-2">
        {dirty && (
          <Button type="button" variant="ghost" onClick={() => setForm(saved)}>
            Discard
          </Button>
        )}
        <Button type="submit" disabled={!dirty || update.isPending || !form.api_model.trim()}>
          Save
        </Button>
      </CardFooter>
    </form>
  );
}

export function AgentCard() {
  const { data, error } = useSettings();
  const saved = data ? pick(data) : null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Agent</CardTitle>
        <CardDescription>Which agent writes reviews and issue comments.</CardDescription>
      </CardHeader>
      {error && <CardContent className="text-sm text-destructive">{error.message}</CardContent>}
      {!saved && !error && (
        <CardContent>
          <div className="h-24 animate-pulse rounded-lg bg-muted" />
        </CardContent>
      )}
      {/* keyed on the saved values so the form resets after a save */}
      {saved && <AgentForm key={JSON.stringify(saved)} saved={saved} />}
    </Card>
  );
}
