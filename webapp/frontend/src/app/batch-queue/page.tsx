"use client";
import { useEffect, useState } from "react";
import { isActive, useApp } from "@/components/app-context";
import { usePoll } from "@/lib/use-poll";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Pause, Play, RefreshCw, Square, Trash2 } from "lucide-react";
import { JobStatus } from "@/components/job-status";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { PageHeader } from "@/components/ui/page-header";
import { Progress } from "@/components/ui/progress";

const when = (seconds?: number) => (seconds ? new Date(seconds * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");
const jobTitle = (j: any) => (j.type === "batch_folder" ? `${j.total_videos || 0} ${j.total_videos === 1 ? "video" : "videos"} from ${folderName(j)}` : j.video_name || j.id);
/** A batch keeps its folder in video_path until its first video starts. */
const folderName = (j: any) => { const parts = String(j.video_path || "").split(/[\\/]/).filter(Boolean); return (/\.\w{2,4}$/.test(parts.at(-1) ?? "") ? parts.at(-2) : parts.at(-1)) || "a folder"; };

export default function BatchQueuePage() {
  const { project, modelStatus, hardware, job, setJob, setLogs, folders, extractionConfig, selectedClasses } = useApp();
  const [folderPath, setFolderPath] = useState("");
  useEffect(() => { setFolderPath((current) => current || folders.input); }, [folders.input]);
  const [locationGroup, setLocationGroup] = useState("");
  const [jobs, setJobs] = useState<any[]>([]);
  const [selectedJobId, setSelectedJobId] = useState<string>("");
  const [queue, setQueue] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const refreshJobs = async () => { try { const r = await api<any>("/api/jobs"); setJobs(r.jobs || []); } catch {} };
  const refreshQueue = async (id: string) => { if (!id) { setQueue([]); return; } try { const r = await api<any>(`/api/batch/jobs/${id}/queue`); setQueue(r.items || []); } catch { setQueue([]); } };

  useEffect(() => { void refreshJobs(); }, [job?.status]);
  useEffect(() => { const id = selectedJobId || job?.id || ""; if (id && !selectedJobId) setSelectedJobId(id); }, [job?.id, selectedJobId]);
  useEffect(() => { void refreshQueue(selectedJobId); }, [selectedJobId]);
  const live = isActive(job) || jobs.some((j) => ["queued", "running"].includes(j.status));
  usePoll(async (signal) => {
    const list = await api<any>("/api/jobs", { signal });
    setJobs(list.jobs || []);
    if (selectedJobId) setQueue((await api<any>(`/api/batch/jobs/${selectedJobId}/queue`, { signal })).items || []);
  }, { enabled: live, interval: 3000, key: selectedJobId });

  const missing: string[] = [];
  if (!folderPath?.trim()) missing.push("a folder");
  if (!modelStatus?.loaded) missing.push("a loaded model");
  const requireGpu = (modelStatus?.require_gpu ?? true) && !modelStatus?.allow_cpu_fallback;
  if (requireGpu && !hardware?.cuda_available) missing.push("a CUDA GPU");
  if (modelStatus?.loaded && !selectedClasses.length) missing.push("selected classes");
  const canStart = missing.length === 0 && !busy;

  const startBatch = async () => {
    setBusy(true); setProblem("");
    try {
      const payload = { project, folder_path: folderPath, model_path: modelStatus?.model_path || undefined, location_group: locationGroup || undefined, config: extractionConfig };
      const r = await api<any>("/api/jobs/batch/start", { method:"POST", body: JSON.stringify(payload) });
      setJob(r.job); setSelectedJobId(r.job_id);
      setLogs(l=>[...l,{ts:Date.now()/1000, level:"INFO", message:`Batch job queued ${r.job_id} (${r.videos} videos)`}]);
    } catch (e:any) { setProblem(e.message || String(e)); }
    finally { setBusy(false); }
  };

  const act = async (id: string, action: "resume" | "pause" | "stop") => {
    setProblem("");
    try { const r = await api<any>(`/api/jobs/${id}/${action}`, { method: "POST" }); setJob(r.job); }
    catch (e: any) { setProblem(e.message || String(e)); }
    void refreshJobs(); void refreshQueue(id);
  };

  const removeJob = async (id: string) => {
    if (!window.confirm("Delete this job from the list?")) return;
    const deleteOutput = window.confirm("Also delete the job's saved output folder?\nOK = delete output frames, Cancel = keep them on disk");
    setProblem("");
    try {
      await api<any>(`/api/jobs/${id}${deleteOutput ? "?delete_output=true" : ""}`, { method: "DELETE" });
      if (selectedJobId === id) setSelectedJobId("");
      if (job?.id === id) setJob(null);
    } catch (e: any) { setProblem(e.message || String(e)); }
    void refreshJobs();
  };

  const selected = jobs.find((j) => j.id === selectedJobId);
  return (
    <div className="space-y-4">
      <PageHeader title="Batch queue">
        <Button variant="ghost" onClick={() => { void refreshJobs(); void refreshQueue(selectedJobId); }}><RefreshCw />Refresh</Button>
      </PageHeader>
      {problem && <Notice tone="error">{problem}</Notice>}

      <Card>
        <CardHeader><CardTitle>Extract a whole folder</CardTitle></CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 items-end gap-3 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_auto]">
            <Field label="Video folder"><Input value={folderPath} onChange={(e) => setFolderPath(e.target.value)} placeholder="D:\datasets\traffic_videos" /></Field>
            <Field label="Location or camera (optional)"><Input value={locationGroup} onChange={(e) => setLocationGroup(e.target.value)} placeholder="Name of the subfolder" /></Field>
            <Button onClick={() => void startBatch()} disabled={!canStart}><Play />{busy ? "Starting..." : "Start batch"}</Button>
          </div>
          {missing.length > 0
            ? <p className="mt-3 text-warn-text">Before you can start, this needs {missing.join(", ")}.</p>
            : <p className="mt-3 text-ink-3">A folder on the computer that runs the app. Videos in its subfolders are included.</p>}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
        <Card>
          <CardHeader><CardTitle>Jobs</CardTitle></CardHeader>
          <div className="max-h-[calc(100dvh-20rem)] min-h-40 divide-y overflow-auto border-t">
            {jobs.map((j) => {
              const can = { resume: ["paused", "failed", "cancelled"].includes(j.status), pause: ["queued", "running"].includes(j.status), stop: ["queued", "running", "paused"].includes(j.status) };
              return (
                <div key={j.id} className={cn("relative px-4 py-3", selectedJobId === j.id ? "bg-accent-soft" : "hover:bg-hover")}>
                  <button type="button" aria-pressed={selectedJobId === j.id} title={`Job ${j.id}`} onClick={() => setSelectedJobId(j.id)} className="block w-full text-left after:absolute after:inset-0">
                    <span className="flex items-center justify-between gap-3"><span className="truncate font-medium">{jobTitle(j)}</span><JobStatus status={j.status} action={j.requested_action} /></span>
                    <span className="mt-1 block truncate text-xs tabular-nums text-ink-3">{[j.project, when(j.created_at), `${(j.saved_frames || 0).toLocaleString()} saved`].filter(Boolean).join(" \u00b7 ")}</span>
                  </button>
                  {can.pause && <Progress label="Job progress" value={j.progress} className="mt-2.5" />}
                  {(can.resume || can.pause || can.stop || !isActive(j)) && (
                    <div className="relative z-10 mt-2.5 flex w-fit gap-2">
                      {can.resume && <Button variant="outline" size="sm" onClick={() => void act(j.id, "resume")}><Play />Resume</Button>}
                      {can.pause && <Button variant="outline" size="sm" onClick={() => void act(j.id, "pause")}><Pause />Pause</Button>}
                      {can.stop && <Button variant="danger" size="sm" onClick={() => void act(j.id, "stop")}><Square />Stop</Button>}
                      {!isActive(j) && <Button variant="ghost" size="sm" title="Delete this job" onClick={() => void removeJob(j.id)}><Trash2 />Delete</Button>}
                    </div>
                  )}
                </div>
              );
            })}
            {jobs.length === 0 && <p className="p-4 text-ink-3">No jobs yet.</p>}
          </div>
        </Card>

        <Card>
          <CardHeader><CardTitle>{selected ? `Videos in this job` : "Videos"}</CardTitle>{selected && <span className="truncate text-ink-3">{jobTitle(selected)}</span>}</CardHeader>
          <div className="overflow-x-auto border-t">
            <table className="data-table">
              <thead><tr><th>Video</th><th className="hidden sm:table-cell">Location</th><th>Status</th><th>Progress</th><th className="text-right">Saved</th></tr></thead>
              <tbody>
                {queue.map((q) => {
                  const total = Math.max(1, Number(q.frame_count||0));
                  const done = Math.max(0, Number(q.last_processed_frame_idx ?? -1) + 1);
                  const pct = Math.min(100, (done/total)*100);
                  return (
                    <tr key={q.id}>
                      <td className="max-w-[280px]"><div className="truncate font-medium" title={q.video_path}>{q.video_name}</div>{q.error ? <div className="mt-0.5 text-xs text-bad-text">{q.error}</div> : null}</td>
                      <td className="hidden max-w-[160px] truncate text-ink-2 sm:table-cell">{q.location_group || "-"}</td>
                      <td><JobStatus status={q.status} /></td>
                      <td className="min-w-[190px]">{q.frame_count ? <><Progress label={`Progress of ${q.video_name}`} value={pct} /><div className="mt-1 text-xs tabular-nums text-ink-3">{pct.toFixed(1)}% of {Number(q.frame_count).toLocaleString()} frames</div></> : <span className="text-ink-3">-</span>}</td>
                      <td className="text-right tabular-nums">{(q.saved_count || 0).toLocaleString()}</td>
                    </tr>
                  );
                })}
                {queue.length === 0 && <tr><td className="text-ink-3" colSpan={5}>{selectedJobId ? "This job has no videos." : "Choose a job to see its videos."}</td></tr>}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}
