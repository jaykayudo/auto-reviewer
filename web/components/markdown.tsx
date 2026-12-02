"use client";

import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { cn } from "@/lib/utils";

const components: Components = {
  h1: (p) => <h3 className="mt-4 mb-2 text-base font-semibold first:mt-0" {...p} />,
  h2: (p) => <h3 className="mt-4 mb-2 text-base font-semibold first:mt-0" {...p} />,
  h3: (p) => <h4 className="mt-3 mb-1.5 text-sm font-semibold first:mt-0" {...p} />,
  h4: (p) => <h4 className="mt-3 mb-1.5 text-sm font-semibold first:mt-0" {...p} />,
  p: (p) => <p className="my-2 leading-relaxed first:mt-0 last:mb-0" {...p} />,
  ul: (p) => <ul className="my-2 list-disc space-y-1 pl-5" {...p} />,
  ol: (p) => <ol className="my-2 list-decimal space-y-1 pl-5" {...p} />,
  a: (p) => <a className="text-primary underline underline-offset-2" target="_blank" rel="noreferrer" {...p} />,
  blockquote: (p) => <blockquote className="my-2 border-l-2 pl-3 text-muted-foreground" {...p} />,
  table: (p) => <table className="my-2 w-full border-collapse text-xs" {...p} />,
  th: (p) => <th className="border px-2 py-1 text-left font-medium" {...p} />,
  td: (p) => <td className="border px-2 py-1" {...p} />,
  code: ({ className, children, ...p }) => {
    const lang = /language-(\w+)/.exec(className ?? "")?.[1];
    const block = lang !== undefined || String(children).includes("\n");
    if (!block) {
      return (
        <code className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]" {...p}>
          {children}
        </code>
      );
    }
    return (
      <span className="my-2 block overflow-hidden rounded-md border">
        {lang === "suggestion" && (
          <span className="block border-b bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-400">
            Suggested change
          </span>
        )}
        <code className="block overflow-x-auto bg-muted/50 px-3 py-2 font-mono text-xs leading-relaxed whitespace-pre" {...p}>
          {String(children).replace(/\n$/, "")}
        </code>
      </span>
    );
  },
  pre: ({ children }) => <>{children}</>,
};

export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cn("text-sm break-words", className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {children}
      </ReactMarkdown>
    </div>
  );
}
