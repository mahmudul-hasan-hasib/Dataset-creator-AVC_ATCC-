"use client";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

/** Shown in place of a page that crashed; navigation keeps working. */
export default function PageError({ error, reset }: { error: Error; reset: () => void }) {
  return (
    <Card role="alert" className="mx-auto mt-16 max-w-lg space-y-4 p-6">
      <h1 className="font-display text-lg font-semibold">This page stopped working</h1>
      <p className="break-words text-ink-2">{error.message}</p>
      <p className="text-ink-2">Running extraction jobs are not affected.</p>
      <div className="flex gap-2">
        <Button onClick={reset}>Try again</Button>
        <Button variant="outline" onClick={() => window.location.reload()}>Reload the app</Button>
      </div>
    </Card>
  );
}
