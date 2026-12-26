import Link from "next/link";
import { isActive, jobNews, type Job } from "@/components/app-context";
import { formatEta } from "@/components/job-status";
import { Disclosure } from "@/components/ui/disclosure";
import { Notice } from "@/components/ui/notice";
import { Row } from "@/components/ui/page-header";
import { Progress } from "@/components/ui/progress";

const SKIP_LABELS: Record<string, string> = {
  no_vehicles: "No vehicles", below_confidence: "Below confidence", too_few_vehicles: "Too few vehicles", blur: "Blurry",
  cooldown: "Too soon after a saved frame", duplicate: "Almost the same as a saved frame", class_cap: "Class limit reached",
};
const LOG = <Link href="/settings?tab=logs" className="underline">Open the log</Link>;
const ranked = (counts: Record<string, number>) => Object.entries(counts).sort((a, b) => b[1] - a[1]);
const total = (counts: Record<string, number>) => Object.values(counts).reduce((n, v) => n + v, 0).toLocaleString();

/** ``here``: the job belongs to the open video. */
export function JobSummary({ job, here }: { job: Job; here: boolean }) {
  const running = job.status === "running";
  const news = jobNews(job);
  return (
    <div className="space-y-3">
      <div className="truncate text-ink-3" title={job.video_name || undefined}>{here ? "" : isActive(job) ? "Working on " : "Last job: "}{job.video_name || "-"}</div>
      <div>
        <Progress label="Job progress" value={job.progress} />
        <div className="mt-1.5 flex justify-between text-[13px] tabular-nums text-ink-3"><span>{job.progress.toFixed(1)}%</span>{running && job.eta_sec != null && <span>{formatEta(job.eta_sec)} left</span>}</div>
      </div>
      <div className="grid grid-cols-3 gap-3">
        <Figure label="Saved frames" value={job.saved_frames} />
        <Figure label="Vehicles found" value={job.detections_found} />
        <Figure label="Frames checked" value={job.scanned_frames} />
      </div>
      {news && <Notice tone={job.status === "failed" ? "error" : job.status === "completed" ? "warn" : "info"}>{news}</Notice>}
      {job.status === "completed" && !job.saved_frames && <Notice tone="warn">No frames were saved. {LOG} to see why.</Notice>}
    </div>
  );
}

const Figure = ({ label, value }: { label: string; value: number }) => <div><div className="font-display text-2xl font-semibold leading-tight">{value.toLocaleString()}</div><div className="text-xs text-ink-3">{label}</div></div>;

export function JobDetails({ job }: { job: Job }) {
  const classes = ranked(job.class_counts), skips = ranked(job.skip_counts);
  return (
    <>
      <Disclosure id="classes" title="Saved vehicles by class" summary={total(job.class_counts)} defaultOpen>
        {classes.length ? classes.map(([name, n]) => <Row key={name} label={name} value={n.toLocaleString()} />) : <p className="text-ink-3">Nothing saved yet.</p>}
      </Disclosure>
      <Disclosure id="skips" title="Skipped frames" summary={total(job.skip_counts)}>
        {skips.length ? skips.map(([reason, n]) => <Row key={reason} label={SKIP_LABELS[reason] ?? reason} value={n.toLocaleString()} />) : <p className="text-ink-3">None.</p>}
      </Disclosure>
      <Disclosure id="run" title="Run details">
        {job.processing_fps != null && job.status === "running" && <Row label="Speed" value={`${job.processing_fps} frames/s`} />}
        <Row label="Saved with low confidence" value={job.low_conf_saved.toLocaleString()} />
        {job.last_reason && <Row label="Last step" value={job.last_reason} wrap />}
        {job.output_dir && <Row label="Results in" value={job.output_dir} wrap />}
        <div className="pt-1">{LOG}</div>
      </Disclosure>
    </>
  );
}
