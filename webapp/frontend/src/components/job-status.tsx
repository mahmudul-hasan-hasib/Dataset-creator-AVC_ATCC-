import { Check, CircleAlert, Clock, LoaderCircle, Pause, Square, type LucideIcon } from "lucide-react";
import { Badge, type Tone } from "@/components/ui/badge";

const STATUS: Record<string, [label: string, tone: Tone, icon: LucideIcon]> = {
  queued: ["Queued", "slate", Clock], running: ["Running", "blue", LoaderCircle], paused: ["Paused", "amber", Pause],
  completed: ["Completed", "green", Check], failed: ["Failed", "red", CircleAlert], cancelled: ["Stopped", "slate", Square],
};

/** State of a job or of one video in it. ``action`` is a pause or stop that was asked for and is not done yet. */
export function JobStatus({ status, action }: { status: string; action?: "pause" | "stop" | null }) {
  const [label, tone, Icon] = STATUS[status] ?? [status, "slate", Clock];
  return <Badge tone={tone}><Icon aria-hidden className={status === "running" ? "animate-spin motion-reduce:animate-none" : undefined} />{action === "pause" ? "Pausing" : action === "stop" ? "Stopping" : label}</Badge>;
}

export function formatEta(seconds: number) {
  const m = Math.floor(seconds / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : m ? `${m} min ${seconds % 60} s` : `${seconds} s`;
}
