"use client";

import { ArrowRightIcon, ChevronRightIcon } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

interface Props {
  icon: LucideIcon;
  title: string;
  description: string;
  placeholder: string;
  pattern: RegExp; // client-side check; the backend validates again
  invalidMessage: string;
  submitLabel: string;
  pending: boolean;
  /** An optional per-run switch (off every time the form appears). */
  option?: { label: string; description: string };
  onSubmit: (url: string, instructions: string | undefined, option: boolean) => void;
}

/** The centered "paste a link" box that starts a run. */
export function UrlStart({
  icon: Icon,
  title,
  description,
  placeholder,
  pattern,
  invalidMessage,
  submitLabel,
  pending,
  option,
  onSubmit,
}: Props) {
  const [url, setUrl] = useState("");
  const [touched, setTouched] = useState(false);
  const [showInstructions, setShowInstructions] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [optionOn, setOptionOn] = useState(false);
  const trimmed = url.trim();
  const valid = pattern.test(trimmed);

  return (
    <div className="flex min-h-full items-center justify-center px-6 py-16">
      <form
        className="w-full max-w-2xl"
        onSubmit={(e) => {
          e.preventDefault();
          setTouched(true);
          if (valid && !pending) onSubmit(trimmed, instructions.trim() || undefined, optionOn);
        }}
      >
        <div className="mb-6 flex flex-col items-center text-center">
          <div className="mb-3 rounded-full bg-primary/10 p-3">
            <Icon className="size-6 text-primary" aria-hidden />
          </div>
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          <p className="mt-1.5 max-w-md text-sm text-muted-foreground">{description}</p>
        </div>

        <div className="flex gap-2">
          <label htmlFor="start-url" className="sr-only">
            Link
          </label>
          <Input
            id="start-url"
            type="url"
            inputMode="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onBlur={() => setTouched(true)}
            placeholder={placeholder}
            autoFocus
            spellCheck={false}
            autoComplete="off"
            aria-invalid={touched && !!trimmed && !valid}
            aria-describedby="start-url-error"
            className="h-11 text-base"
          />
          <Button type="submit" size="lg" className="h-11 px-4" disabled={pending || !trimmed}>
            {submitLabel}
            <ArrowRightIcon aria-hidden />
          </Button>
        </div>
        <p id="start-url-error" role="alert" className="mt-2 min-h-5 text-xs text-destructive">
          {touched && trimmed && !valid ? invalidMessage : ""}
        </p>

        {option && (
          <label className="mb-3 flex cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5">
            <Switch checked={optionOn} onCheckedChange={setOptionOn} className="mt-0.5" />
            <span>
              <span className="block text-sm font-medium">{option.label}</span>
              <span className="block text-xs text-muted-foreground">{option.description}</span>
            </span>
          </label>
        )}

        <button
          type="button"
          onClick={() => setShowInstructions((s) => !s)}
          aria-expanded={showInstructions}
          className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <ChevronRightIcon className={cn("size-3.5 transition-transform", showInstructions && "rotate-90")} aria-hidden />
          Extra instructions for the agent
        </button>
        {showInstructions && (
          <Textarea
            aria-label="Extra instructions for the agent"
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            rows={3}
            placeholder="e.g. Focus on error handling and the new caching logic."
            className="mt-2"
          />
        )}
      </form>
    </div>
  );
}
