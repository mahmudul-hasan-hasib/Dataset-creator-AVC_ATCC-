import { cn } from "@/lib/utils";

const TONES = { slate: "bg-hover text-ink-2", green: "bg-good-soft text-good-text", red: "bg-bad-soft text-bad-text", blue: "bg-accent-soft text-accent-text", amber: "bg-warn-soft text-warn-text" };
export type Tone = keyof typeof TONES;

export function Badge({ children, tone = "slate", className, title }: { children: React.ReactNode; tone?: Tone; className?: string; title?: string }) {
  return <span title={title} className={cn("inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium [&>svg]:h-3 [&>svg]:w-3", TONES[tone], className)}>{children}</span>;
}
