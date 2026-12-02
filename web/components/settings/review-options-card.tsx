"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useSettings, useUpdateSettings } from "@/hooks/queries";

function OptionsForm({ maxChars, globs }: { maxChars: number; globs: string[] }) {
  const [chars, setChars] = useState(String(maxChars));
  const [globText, setGlobText] = useState(globs.join("\n"));
  const update = useUpdateSettings();
  const parsedGlobs = globText
    .split("\n")
    .map((g) => g.trim())
    .filter(Boolean);
  const charsNum = Number(chars);
  const valid = Number.isInteger(charsNum) && charsNum >= 1000;
  const dirty = charsNum !== maxChars || parsedGlobs.join("\n") !== globs.join("\n");

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        update.mutate({ review_max_diff_chars: charsNum, diff_exclude_globs: parsedGlobs });
      }}
    >
      <CardContent className="grid gap-4">
        <div className="grid gap-1.5">
          <label htmlFor="max-chars" className="text-sm font-medium">
            Diff size included in the prompt
          </label>
          <div className="flex items-center gap-2">
            <Input
              id="max-chars"
              type="number"
              min={1000}
              step={1000}
              value={chars}
              onChange={(e) => setChars(e.target.value)}
              className="w-40"
              aria-invalid={!valid}
            />
            <span className="text-sm text-muted-foreground">characters</span>
          </div>
          <p className="text-xs text-muted-foreground">
            Bigger pull requests are reviewed one file at a time, with the agent fetching each file&apos;s diff.
          </p>
        </div>
        <div className="grid gap-1.5">
          <label htmlFor="globs" className="text-sm font-medium">
            Files to skip
          </label>
          <Textarea
            id="globs"
            value={globText}
            onChange={(e) => setGlobText(e.target.value)}
            rows={6}
            spellCheck={false}
            className="font-mono text-xs"
          />
          <p className="text-xs text-muted-foreground">
            One pattern per line, matched against the path or file name (lockfiles, build output).
          </p>
        </div>
      </CardContent>
      <CardFooter className="mt-5 justify-end">
        <Button type="submit" disabled={!dirty || !valid || update.isPending}>
          Save
        </Button>
      </CardFooter>
    </form>
  );
}

export function ReviewOptionsCard() {
  const { data } = useSettings();
  return (
    <Card>
      <CardHeader>
        <CardTitle>Review options</CardTitle>
        <CardDescription>How much of the diff the agent gets up front.</CardDescription>
      </CardHeader>
      {data ? (
        <OptionsForm
          key={`${data.review_max_diff_chars}|${data.diff_exclude_globs.join(",")}`}
          maxChars={data.review_max_diff_chars}
          globs={data.diff_exclude_globs}
        />
      ) : (
        <CardContent>
          <div className="h-32 animate-pulse rounded-lg bg-muted" />
        </CardContent>
      )}
    </Card>
  );
}
