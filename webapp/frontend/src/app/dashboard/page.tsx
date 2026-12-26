"use client";
import { useEffect, useState } from "react";
import { isActive, jobNews, useApp } from "@/components/app-context";
import { usePoll } from "@/lib/use-poll";
import { Download, Eye, RefreshCw } from "lucide-react";
import { api, mediaUrl } from "@/lib/api";
import { JobStatus } from "@/components/job-status";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClass } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { PageHeader, Row } from "@/components/ui/page-header";
import { Progress } from "@/components/ui/progress";

const videos = (n: number) => `${n} ${n === 1 ? "video" : "videos"}`;
const ORIGINS = [["ai_standard", "Found by the AI"], ["ai_low_confidence", "Low confidence"], ["ai_rare_class", "Rare class"], ["manual_override", "Saved by hand"]] as const;

export default function DashboardPage() {
  const { project, job, classes } = useApp();
  const [datasets, setDatasets] = useState<any[]>([]);
  const [stats, setStats] = useState<any>({by_status:{}, by_trigger:{}});
  const [exportPreview, setExportPreview] = useState<any>(null);
  const [datasetVersion, setDatasetVersion] = useState("v1");
  const [splitRatio, setSplitRatio] = useState("0.7,0.2,0.1");
  const [exporting, setExporting] = useState(false);
  const [scope, setScope] = useState<"accepted" | "all">("accepted");
  const [exportError, setExportError] = useState("");
  const body = () => JSON.stringify({ project, dataset_version: datasetVersion, split_ratio: splitRatio.split(",").map((s) => Number(s.trim())), include_statuses: scope === "all" ? ["accepted", "pending_review"] : ["accepted"] });
  const counts = (job?.class_counts || {}) as Record<string, number>;
  const displayClasses = (classes && classes.length ? classes : Object.keys(counts));
  const byStatus = (status: string) => Number(stats.by_status?.[status] || 0);
  const accepted = byStatus("accepted"), pending = byStatus("pending_review"), rejected = byStatus("rejected"), saved = accepted + pending + rejected;
  const ranked = [...displayClasses].sort((a, b) => (counts[b] || 0) - (counts[a] || 0));
  const most = Math.max(1, ...Object.values(counts));

  const refreshDatasets = async () => { try { const r = await api<any>(`/api/datasets?project=${encodeURIComponent(project)}`); setDatasets(r.datasets || []); } catch {} };
  const refreshStats = async () => { try { const r = await api<any>(`/api/frames/stats?project=${encodeURIComponent(project)}`); setStats(r.stats ?? { by_status: {}, by_trigger: {} }); } catch {} };
  const loadPreview = async () => {
    try { setExportPreview(await api<any>("/api/export/preview", { method: "POST", body: body() })); setExportError(""); }
    catch (e: any) { setExportError(e.message || String(e)); }
  };
  const doExport = async () => {
    setExporting(true);
    try {
      const r = await api<any>("/api/export/roboflow", { method: "POST", body: body(), timeoutMs: 600000 });
      setExportError("");
      setExportPreview(r.preview); await refreshDatasets(); await refreshStats();
      if (r.download_url) window.location.href = mediaUrl(r.download_url);
    } catch (e: any) { setExportError(e.message || String(e)); }
    finally { setExporting(false); }
  };

  useEffect(() => { void refreshDatasets(); void refreshStats(); }, [project, job?.status]);
  usePoll(async (signal) => {
    const r = await api<any>(`/api/frames/stats?project=${encodeURIComponent(project)}`, { signal });
    setStats(r.stats ?? { by_status: {}, by_trigger: {} });
  }, { enabled: isActive(job), interval: 5000, key: project });

  return (
    <div className="space-y-4">
      <PageHeader title="Dataset & export">
        <Button variant="ghost" onClick={()=>{void refreshDatasets(); void refreshStats();}}><RefreshCw />Refresh</Button>
      </PageHeader>

      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Frames in {project}</CardTitle></CardHeader>
          <CardContent className="space-y-5">
            <div>
              <div className="flex items-baseline gap-2"><span className="font-display text-4xl font-semibold">{saved.toLocaleString()}</span><span className="text-ink-3">saved frames</span></div>
              <div role="img" aria-label={`${accepted} accepted, ${pending} to review, ${rejected} rejected`} className="mt-3 flex h-2 gap-0.5 overflow-hidden rounded-full">
                {accepted > 0 && <div className="bg-good" style={{ flexGrow: accepted }} title={`${accepted} accepted`} />}
                {(pending > 0 || !saved) && <div className="bg-track" style={{ flexGrow: pending || 1 }} title={`${pending} to review`} />}
                {rejected > 0 && <div className="bg-bad" style={{ flexGrow: rejected }} title={`${rejected} rejected`} />}
              </div>
              <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1">
                <Part color="bg-good" label="Accepted" value={accepted} /><Part color="bg-track" label="To review" value={pending} /><Part color="bg-bad" label="Rejected" value={rejected} />
              </div>
            </div>
            <div className="border-t pt-3"><h3 className="mb-1 text-[13px] font-medium text-ink-2">Why they were saved</h3>{ORIGINS.map(([key, label]) => <Row key={key} label={label} value={Number(stats.by_trigger?.[key] || 0).toLocaleString()} />)}</div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Export for Roboflow</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Field label="Frames"><Select value={scope} onChange={(e) => setScope(e.target.value as "accepted" | "all")}><option value="accepted">Accepted in Review</option><option value="all">All except rejected</option></Select></Field>
              <Field label="Version"><Input value={datasetVersion} onChange={e=>setDatasetVersion(e.target.value)} placeholder="v1" /></Field>
              <Field label="Train, valid, test"><Input value={splitRatio} onChange={e=>setSplitRatio(e.target.value)} placeholder="0.7,0.2,0.1" /></Field>
            </div>
            <p className="text-ink-3">Combines all videos of {project}. Each video goes entirely into one part, so similar frames never end up in both train and valid.</p>
            <div className="flex flex-wrap gap-2"><Button onClick={()=>void doExport()} disabled={exporting}><Download />{exporting?"Exporting...":"Export .zip"}</Button><Button variant="outline" onClick={()=>void loadPreview()}><Eye />Preview split</Button></div>
            {exportError && <Notice tone="error">{exportError}</Notice>}
            {exportPreview && (
              <div className="space-y-3 rounded-md bg-inset p-3">
                <p className="text-ink-2">{exportPreview.total_accepted_frames} frames from {videos(exportPreview.total_videos)} in {Object.keys(exportPreview.groups||{}).length === 1 ? "1 group" : `${Object.keys(exportPreview.groups||{}).length} groups`}</p>
                <div className="grid grid-cols-3 gap-3">
                  {["train","valid","test"].map(s => (
                    <div key={s}><div className="font-display text-xl font-semibold">{(exportPreview.counts?.[s]||0).toLocaleString()}</div><div className="text-xs text-ink-3"><span className="capitalize">{s}</span>, {videos((exportPreview.split?.[s]||[]).length)}</div></div>
                  ))}
                </div>
                {exportPreview.warnings?.length ? <p className="text-warn-text">{exportPreview.warnings.join(" ")}</p> : null}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader><CardTitle>Exported datasets</CardTitle></CardHeader>
        <div className="overflow-x-auto border-t">
          <table className="data-table">
            <thead><tr><th>Name</th><th>Type</th><th className="text-right">Images</th><th>Contains</th><th /></tr></thead>
            <tbody>
              {datasets.map((d, i) => (
                <tr key={i}>
                  <td className="font-medium">{d.name || d.video_name}</td>
                  <td className="capitalize text-ink-2">{d.kind || "dataset"}</td>
                  <td className="text-right tabular-nums">{d.images_count?.toLocaleString() ?? "-"}</td>
                  <td><div className="flex gap-1">{d.has_yaml && <Badge>YOLO</Badge>}{d.has_coco && <Badge>COCO</Badge>}{d.has_manifest && <Badge>Manifest</Badge>}</div></td>
                  <td className="text-right">{d.download_path ? <a className={buttonClass({ variant: "outline", size: "sm" })} href={mediaUrl(d.download_path)}><Download />Download</a> : "-"}</td>
                </tr>
              ))}
              {datasets.length === 0 && <tr><td className="text-ink-3" colSpan={5}>No exports yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </Card>

      <Card>
        <CardHeader><CardTitle>Latest extraction</CardTitle>{job && <JobStatus status={job.status} action={job.requested_action} />}</CardHeader>
        <CardContent>
          {job ? (
            <div className="grid grid-cols-1 gap-x-10 gap-y-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
              <div>
                <div className="truncate font-medium" title={job.video_name || undefined}>{job.video_name || job.id}</div>
                <Progress label="Job progress" value={job.progress} className="mb-1.5 mt-3" />
                <div className="mb-3 flex justify-between text-[13px] tabular-nums text-ink-3"><span>{job.progress.toFixed(1)}%</span><span>{(job.total_videos ?? 1) > 1 ? `${job.completed_videos ?? 0} of ${job.total_videos} videos` : `Frame ${job.current_frame.toLocaleString()} / ${job.total_frames.toLocaleString()}`}</span></div>
                <Row label="Frames checked" value={job.scanned_frames.toLocaleString()} />
                <Row label="Duplicates skipped" value={job.duplicates_skipped.toLocaleString()} />
                <Row label="Vehicles in saved frames" value={job.vehicles_extracted.toLocaleString()} />
                <Row label="Saved with low confidence" value={job.low_conf_saved.toLocaleString()} />
                {(jobNews(job) || isActive(job)) && <Row label="Last step" value={job.last_reason || "-"} wrap />}
              </div>
              <div>
                <h3 className="mb-2 text-[13px] font-medium text-ink-2">Saved vehicles by class</h3>
                <ul className="gap-x-10 sm:columns-2">
                  {ranked.map((c) => (
                    <li key={c} title={`${c}: ${(counts[c] || 0).toLocaleString()}`} className="grid break-inside-avoid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_3.5rem] items-center gap-3 py-1">
                      <span className={counts[c] ? "truncate" : "truncate text-ink-3"}>{c}</span>
                      <span className="h-2">{counts[c] ? <span className="block h-full rounded-r bg-accent" style={{ width: `${(100 * counts[c]) / most}%`, minWidth: 2 }} /> : null}</span>
                      <span className="text-right tabular-nums text-ink-2">{(counts[c] || 0).toLocaleString()}</span>
                    </li>
                  ))}
                </ul>
                {!ranked.length && <p className="text-ink-3">The classes appear when the model is loaded.</p>}
              </div>
            </div>
          ) : <p className="text-ink-3">Nothing was extracted yet.</p>}
        </CardContent>
      </Card>
    </div>
  );
}

const Part = ({ color, label, value }: { color: string; label: string; value: number }) => <span className="flex items-center gap-2"><span aria-hidden className={`h-2.5 w-2.5 rounded-sm ${color}`} />{label}<span className="font-semibold tabular-nums">{value.toLocaleString()}</span></span>;
