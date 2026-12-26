import { cn } from "@/lib/utils";

/** The title of a page with its buttons. ``tabs`` share the line, which leaves more room for the page itself. */
export function PageHeader({ title, tabs, children }: { title: string; tabs?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className={cn("flex flex-wrap justify-between gap-x-2", tabs ? "items-end border-b sm:gap-x-8" : "min-h-9 items-center gap-y-3")}>
      <h1 className={cn("font-display text-[22px] font-semibold leading-none", tabs && "flex h-11 items-center")}>{title}</h1>
      {tabs && <div className="order-last w-full sm:order-none sm:w-auto sm:flex-1">{tabs}</div>}
      {children && <div className={cn("flex flex-wrap items-center gap-2", tabs && "pb-2")}>{children}</div>}
    </div>
  );
}

/** One name and value per line. */
export function Row({ label, value, wrap }: { label: string; value: React.ReactNode; wrap?: boolean }) {
  return <div className="flex items-baseline justify-between gap-4 py-1"><span className="shrink-0 text-ink-3">{label}</span><span className={wrap ? "min-w-0 text-right [overflow-wrap:anywhere]" : "truncate text-right tabular-nums"} title={typeof value === "string" ? value : undefined}>{value}</span></div>;
}
