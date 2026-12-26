import { cn } from "@/lib/utils";

type Option<T extends string> = { value: T; label: string; title?: string };
type Props<T extends string> = { label: string; value: T; options: readonly Option<T>[]; onChange: (value: T) => void; className?: string };

/** A choice between a few values that are all worth seeing. */
export function Segmented<T extends string>({ label, value, options, onChange, className, stacked, small }: Props<T> & { stacked?: boolean; small?: boolean }) {
  return (
    <div role="group" aria-label={label} className={cn("flex gap-0.5 rounded-md bg-well p-0.5", stacked && "flex-col", className)}>
      {options.map((o) => (
        <button key={o.value} type="button" title={o.title} aria-pressed={value === o.value} onClick={() => onChange(o.value)}
          className={cn("flex-1 whitespace-nowrap rounded-[5px] font-medium transition-colors", small ? "h-7 px-1.5 text-[13px] sm:px-2" : "h-8 px-3", value === o.value ? "bg-raised text-ink shadow-sm" : "text-ink-2 hover:text-ink")}>{o.label}</button>
      ))}
    </div>
  );
}

/** The sections of a page, for a PageHeader. */
export function Tabs<T extends string>({ label, value, options, onChange, className }: Props<T>) {
  return (
    <div role="tablist" aria-label={label} className={cn("flex gap-5", className)}>
      {options.map((o) => (
        <button key={o.value} type="button" role="tab" title={o.title} aria-selected={value === o.value} onClick={() => onChange(o.value)}
          className={cn("-mb-px h-11 border-b-2 pt-0.5 font-medium transition-colors", value === o.value ? "border-accent text-ink" : "border-transparent text-ink-3 hover:text-ink")}>{o.label}</button>
      ))}
    </div>
  );
}
