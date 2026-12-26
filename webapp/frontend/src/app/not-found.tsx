import Link from "next/link";
import { buttonClass } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

/** An address that does not exist. The page Next.js shows by default ignores the chosen colour mode. */
export default function NotFound() {
  return (
    <Card className="mx-auto mt-16 max-w-lg space-y-4 p-6">
      <h1 className="font-display text-lg font-semibold">This page does not exist</h1>
      <p className="text-ink-2">The address may be old or mistyped.</p>
      <Link href="/workspace" className={buttonClass()}>Open Workspace</Link>
    </Card>
  );
}
