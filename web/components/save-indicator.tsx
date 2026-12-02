import { CircleAlertIcon, CloudIcon, LoaderCircleIcon } from "lucide-react";

import type { SaveState } from "@/hooks/use-autosave";

export function SaveIndicator({ state }: { state: SaveState }) {
  if (state === "saving")
    return (
      <>
        <LoaderCircleIcon className="size-3.5 animate-spin" aria-hidden /> Saving…
      </>
    );
  if (state === "error")
    return (
      <>
        <CircleAlertIcon className="size-3.5 text-destructive" aria-hidden /> Not saved
      </>
    );
  return (
    <>
      <CloudIcon className="size-3.5" aria-hidden /> Saved
    </>
  );
}
