import { CircleAlert, CircleCheck, Info, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/utils";

const TONES = {
  info: { icon: Info, className: "bg-accent-soft text-accent-text" },
  success: { icon: CircleCheck, className: "bg-good-soft text-good-text" },
  warn: { icon: TriangleAlert, className: "bg-warn-soft text-warn-text" },
  error: { icon: CircleAlert, className: "bg-bad-soft text-bad-text" },
};
export type Message = { tone: keyof typeof TONES; text: string };

export function Notice({ tone = "info", action, className, children }: { tone?: keyof typeof TONES; action?: React.ReactNode; className?: string; children: React.ReactNode }) {
  const { icon: Icon, className: colors } = TONES[tone];
  return (
    <div role={tone === "error" ? "alert" : "status"} className={cn("flex items-start gap-2.5 rounded-md px-3 py-2.5", colors, className)}>
      <Icon aria-hidden className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">{children}</div>
      {action}
    </div>
  );
}
