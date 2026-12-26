"use client";
import { ChevronRight } from "lucide-react";
import { useStored } from "@/lib/use-stored";
import { cn } from "@/lib/utils";

/** A section that is closed until needed. The browser remembers what was left open (by ``id``). */
export function Disclosure({ id, title, summary, defaultOpen = false, className, children }: { id: string; title: string; summary?: React.ReactNode; defaultOpen?: boolean; className?: string; children: React.ReactNode }) {
  const [open, setOpen] = useStored(`open:${id}`, defaultOpen);
  return (
    <details open={open} onToggle={(e) => { if (e.currentTarget.open !== open) setOpen(e.currentTarget.open); }} className={cn("group/section", className)}>
      <summary className="-mx-1.5 flex cursor-pointer select-none list-none items-center gap-1.5 rounded-md px-1.5 py-2 font-medium hover:bg-hover">
        <ChevronRight aria-hidden className="h-4 w-4 shrink-0 text-ink-3 transition-transform group-open/section:rotate-90" />
        {title}{summary !== undefined && <span className="ml-auto truncate pl-3 font-normal tabular-nums text-ink-3">{summary}</span>}
      </summary>
      <div className="pb-3 pt-1.5">{children}</div>
    </details>
  );
}
