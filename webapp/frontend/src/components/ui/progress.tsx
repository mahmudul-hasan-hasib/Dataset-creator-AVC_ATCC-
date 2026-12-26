import { cn } from "@/lib/utils";

export function Progress({ value, label, tone = "accent", className }: { value: number; label: string; tone?: "accent" | "good"; className?: string }) {
  const percent = Math.min(100, Math.max(0, value || 0));
  return (
    <div role="progressbar" aria-label={label} aria-valuenow={Math.round(percent)} aria-valuemin={0} aria-valuemax={100} className={cn("h-1.5 overflow-hidden rounded-full bg-track", className)}>
      <div className={cn("h-full rounded-full transition-[width] duration-300", tone === "good" ? "bg-good" : "bg-accent")} style={{ width: `${percent}%` }} />
    </div>
  );
}
