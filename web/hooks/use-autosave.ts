"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

export type SaveState = "saved" | "saving" | "error";

/**
 * Debounced autosave. `schedule(value)` saves after a short pause in typing;
 * `flush()` saves anything pending right away (call it before publishing).
 * Saves run one after another, and pending edits are saved on unmount.
 */
export function useAutosave<T>(save: (value: T) => Promise<unknown>, delayMs = 700) {
  const [state, setState] = useState<SaveState>("saved");
  const latest = useRef<{ value: T } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const chain = useRef<Promise<void>>(Promise.resolve());
  const saveRef = useRef(save);
  useEffect(() => {
    saveRef.current = save;
  }, [save]);

  const flush = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    const pending = latest.current;
    latest.current = null;
    if (pending) {
      chain.current = chain.current.then(async () => {
        try {
          await saveRef.current(pending.value);
          setState(latest.current ? "saving" : "saved");
        } catch (e) {
          setState("error");
          toast.error(`Couldn't save: ${(e as Error).message}`);
          throw e;
        }
      });
    }
    await chain.current;
  }, []);

  const schedule = useCallback(
    (value: T) => {
      latest.current = { value };
      setState("saving");
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void flush().catch(() => {}), delayMs);
    },
    [flush, delayMs],
  );

  useEffect(() => () => void flush().catch(() => {}), [flush]);

  return { state, schedule, flush };
}
