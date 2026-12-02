export function EditorSkeleton() {
  return (
    <div className="mx-auto w-full max-w-4xl space-y-4 px-6 py-8" aria-busy="true" aria-label="Loading review">
      <div className="h-7 w-2/3 animate-pulse rounded bg-muted" />
      <div className="h-4 w-1/3 animate-pulse rounded bg-muted" />
      <div className="h-48 animate-pulse rounded-xl bg-muted" />
      <div className="h-64 animate-pulse rounded-xl bg-muted" />
    </div>
  );
}
