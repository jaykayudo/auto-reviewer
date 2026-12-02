"use client";

import { useState } from "react";

import { Markdown } from "@/components/markdown";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

interface Props {
  value: string;
  onChange: (value: string) => void;
  label: string; // accessible name
  rows?: number;
  placeholder?: string;
  className?: string;
}

/** Markdown textarea with a Write / Preview switch. */
export function MarkdownEditor({ value, onChange, label, rows = 6, placeholder, className }: Props) {
  const [preview, setPreview] = useState(false);
  return (
    <div className={cn("rounded-lg border bg-background", className)}>
      <div className="flex items-center gap-1 border-b px-2 py-1" role="tablist" aria-label={`${label} view`}>
        {(["Write", "Preview"] as const).map((mode) => {
          const active = (mode === "Preview") === preview;
          return (
            <button
              key={mode}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setPreview(mode === "Preview")}
              className={cn(
                "rounded px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground",
                active && "bg-muted text-foreground",
              )}
            >
              {mode}
            </button>
          );
        })}
        <span className="ml-auto pr-1 text-[11px] text-muted-foreground">Markdown</span>
      </div>
      {preview ? (
        <div className="min-h-24 px-3 py-2">
          {value.trim() ? <Markdown>{value}</Markdown> : <p className="text-sm text-muted-foreground">Nothing to preview.</p>}
        </div>
      ) : (
        <Textarea
          aria-label={label}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          rows={rows}
          placeholder={placeholder}
          className="rounded-t-none border-0 font-mono text-[13px] shadow-none focus-visible:ring-0"
        />
      )}
    </div>
  );
}
