"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Camera, CircleAlert, Pause, Play, Plus, RefreshCw, RotateCcw, ScanSearch, Square, Trash2 } from "lucide-react";
import { isActive, useApp, type Job, type ModelStatus } from "@/components/app-context";
import { VideoPlayer, type PlayerHandle, type PlayerStats, type PreviewState } from "@/components/video-player";
import { JobStatus } from "@/components/job-status";
import { Shortcuts } from "@/components/shortcuts";
import { FolderField } from "@/components/workspace/folder-field";
import { JobDetails, JobSummary } from "@/components/workspace/job-summary";
import { DetectionState, PreviewBadge, Timeline, VideoDetails } from "@/components/workspace/player-parts";
import { api, apiForm } from "@/lib/api";
import { getCurrentFrame, setCurrentFrame } from "@/lib/frame-store";
import { SPEEDS, clampFrame } from "@/lib/playback";
import { cn } from "@/lib/utils";
import { Button, ButtonGroup, FileButton, buttonClass } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Disclosure } from "@/components/ui/disclosure";
import { Checkbox, Field, Input, Select } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { Segmented } from "@/components/ui/tabs";

type ServerVideo = { name: string; path: string; size: number };
type OpenResult = { video_path: string; video_name: string; meta: { path: string; fps: number; frame_count: number; width: number; height: number } };

const MODES = [{ value: "AI Mode", label: "AI mode", title: "Play also extracts frames from the video" }, { value: "Manual Mode", label: "Manual", title: "Play only shows the video; you start the extraction or save single frames" }] as const;
const SHORTCUTS: [string[], string][] = [[["Space", "S"], "Save the frame"], [["P"], "Play or pause"], [["\u2190", "\u2192"], "1 frame"], [["A", "D"], "10 frames"], [["J", "L"], "50 frames"]];
const STEP_KEYS: Record<number, string> = { [-50]: "J", [-10]: "A", [-1]: "\u2190", 1: "\u2192", 10: "D", 50: "L" };
const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function WorkspacePage() {
  const {
    project, mode, setMode, modelStatus, hardware, refreshModel, selectedClasses, health, refreshHealth,
    videoPath, setVideoPath, videoName, setVideoName, videoMeta, setVideoMeta,
    confidence, showOverlay, setShowOverlay, speed, setSpeed, exportCoco, extractionConfig,
    locationGroup, setLocationGroup, folders, saveFolder, job, setJob, setLogs,
  } = useApp();

  const player = useRef<PlayerHandle>(null);
  const lastSave = useRef(0);
  const [playing, setPlaying] = useState(false);
  const [stats, setStats] = useState<PlayerStats | null>(null);
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [followJob, setFollowJob] = useState(true);
  const [startAt, setStartAt] = useState<"beginning" | "current">("beginning");
  const [videos, setVideos] = useState<ServerVideo[]>([]);
  const [busy, setBusy] = useState<"" | "open" | "save" | "job">("");
  const [msg, setMsg] = useState({ level: "INFO", text: "Ready" });

  const total = videoMeta?.frame_count || 0;
  const fps = videoMeta?.fps || 30;

  const note = useCallback((level: string, message: string) => {
    setMsg({ level, text: message });
    setLogs((l) => [...l.slice(-999), { ts: Date.now() / 1000, level, message }]);
  }, [setLogs]);

  // ---- videos ----
  const applyVideo = (res: OpenResult) => {
    setPlaying(false); setStats(null); setPreview(null); setCurrentFrame(0);
    setVideoPath(res.video_path); setVideoName(res.video_name); setVideoMeta(res.meta);
    setLocationGroup((res.video_name || "default").replace(/\.[^.]+$/, ""));
    note("INFO", `Opened ${res.video_name}`);
  };
  const openVideo = async (path: string) => {
    if (!path) return;
    setBusy("open");
    try { applyVideo(await api<OpenResult>("/api/video/open", { method: "POST", body: JSON.stringify({ path }) })); }
    catch (e) { note("ERROR", `Could not open the video: ${errorText(e)}`); }
    finally { setBusy(""); }
  };
  const loadVideos = async (autoOpen: boolean) => {
    try {
      const list = (await api<{ videos: ServerVideo[] }>("/api/videos")).videos;
      setVideos(list);
      if (autoOpen && !list.length) setMsg({ level: "INFO", text: "The input folder has no videos yet. Put videos in it, then refresh the list." });
      if (!autoOpen || videoPath || !list.length) return;
      const current = (await api<{ job: Job | null }>("/api/jobs/current")).job;
      const wanted = isActive(current) && list.find((v) => v.path === current?.video_path);
      await openVideo((wanted || list[0]).path);
    } catch (e) { note("ERROR", `Could not list videos: ${errorText(e)}`); }
  };
  const backendUp = health?.ok === true;
  useEffect(() => {
    if (backendUp) void loadVideos(true);
    // Runs on first contact with the backend and again after an outage.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backendUp]);
  const uploadVideo = async (file: File) => {
    setBusy("open"); setMsg({ level: "INFO", text: `Uploading ${file.name}...` });
    try {
      const form = new FormData(); form.append("file", file);
      applyVideo(await apiForm<OpenResult>("/api/video/upload", form));
      void loadVideos(false);
    } catch (e) { note("ERROR", `Upload failed: ${errorText(e)}`); }
    finally { setBusy(""); }
  };
  const removeVideo = async () => {
    const current = videos.find((v) => v.path === videoPath);
    if (!current || busy) return;
    if (!window.confirm(`Remove "${current.name}" from the input folder?`)) return;
    setBusy("open");
    try {
      const rel = current.name.replace(/\\/g, "/").split("/").map(encodeURIComponent).join("/");
      await api(`/api/videos/${rel}`, { method: "DELETE" });
      setPlaying(false); setStats(null); setPreview(null); setCurrentFrame(0);
      setVideoPath(""); setVideoName(""); setVideoMeta(null);
      await loadVideos(false);
      note("INFO", `Removed ${current.name}`);
    } catch (e) { note("ERROR", `Could not remove video: ${errorText(e)}`); }
    finally { setBusy(""); }
  };

  // ---- transport ----
  const seek = (frame: number) => { if (videoMeta) player.current?.seek(frame); };
  const step = (delta: number) => { setPlaying(false); seek(clampFrame(getCurrentFrame() + delta, total)); };

  const saveFrame = async () => {
    if (!videoMeta || Date.now() - lastSave.current < 250) return;
    lastSave.current = Date.now();
    const frame = getCurrentFrame();
    setBusy("save");
    try {
      await api("/api/capture", { method: "POST", body: JSON.stringify({ project, video_path: videoPath, frame_index: frame, include_detections: false, confidence, selected_classes: selectedClasses, export_coco: exportCoco, location_group: locationGroup || videoName || "default" }) });
      note("MANUAL", `Saved frame ${frame}`);
    } catch (e) { note("ERROR", `Could not save frame ${frame}: ${errorText(e)}`); }
    finally { setBusy(""); }
  };

  const keys = useRef<(e: KeyboardEvent) => void>(() => undefined);
  keys.current = (e) => {
    const el = e.target as HTMLElement | null;
    const typing = el?.isContentEditable || ["TEXTAREA", "SELECT"].includes(el?.tagName ?? "") || (el instanceof HTMLInputElement && !["range", "checkbox"].includes(el.type));
    if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
    const actions: Record<string, () => void> = {
      " ": () => void saveFrame(), s: () => void saveFrame(), p: () => videoMeta && setPlaying((v) => !v),
      arrowleft: () => step(-1), arrowright: () => step(1), a: () => step(-10), d: () => step(10), j: () => step(-50), l: () => step(50),
    };
    const action = actions[e.key.toLowerCase()];
    if (action) { e.preventDefault(); action(); }
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => keys.current(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // ---- job ----
  const status = job?.status;
  const jobFrame = job?.current_frame;
  const jobOnThisVideo = !!job && job.video_path === videoPath;
  useEffect(() => {
    if (followJob && status === "running" && jobOnThisVideo && !playing && typeof jobFrame === "number") player.current?.seek(jobFrame);
  }, [jobFrame, status, jobOnThisVideo, followJob, playing]);

  // The line under the player must not go on saying "started" after the job has ended.
  const seen = useRef<{ id?: string; status?: string }>({});
  useEffect(() => {
    const before = seen.current;
    seen.current = { id: job?.id, status };
    if (!jobOnThisVideo || !status || before.id !== job?.id || before.status === status) return;
    const text = ({ running: "Extraction is running", paused: "Extraction paused", cancelled: "Extraction stopped", completed: "Extraction completed", failed: "Extraction failed" } as Record<string, string>)[status];
    if (text) setMsg({ level: status === "failed" ? "ERROR" : "INFO", text });
  }, [job?.id, status, jobOnThisVideo]);

  const requireGpu = (modelStatus?.require_gpu ?? true) && !modelStatus?.allow_cpu_fallback;
  const blockers: { label: string; href?: string; wait?: boolean }[] = []; // wait: it passes by itself
  if (!backendUp) blockers.push({ label: health ? `Backend not reachable at ${health.base}` : "Connecting to the backend" });
  else {
    if (!videoPath) blockers.push({ label: "No video open", href: "#video" });
    if (!modelStatus?.loaded) blockers.push({ label: !modelStatus || modelStatus.loading ? "Model is loading" : "No model loaded", href: "/settings", wait: !modelStatus || modelStatus.loading });
    else if (!selectedClasses.length) blockers.push({ label: "No classes selected", href: "/settings?tab=classes" });
    if (requireGpu && hardware && !hardware.cuda_available) blockers.push({ label: "CUDA GPU required", href: "/settings" });
  }
  const ready = blockers.length === 0; // Play may queue a second video while a job runs
  if (isActive(job)) blockers.push({ label: `A job is ${status}`, wait: true });
  // What the page does not already say elsewhere: a lost backend and a failed model have notices of their own.
  const modelFailed = !!modelStatus?.error && !modelStatus.loaded && !modelStatus.loading;
  const reasons = !backendUp || (jobOnThisVideo && isActive(job)) ? [] : blockers.filter((b) => b.href !== "#video" && !(modelFailed && b.label === "No model loaded"));

  const startJob = async (auto = false) => {
    setBusy("job");
    try {
      const res = await api<{ job: Job; job_id: string; created: boolean }>("/api/jobs/start", {
        method: "POST",
        body: JSON.stringify({ auto, project, video_path: videoPath, model_path: modelStatus?.model_path, location_group: locationGroup || undefined, config: { ...extractionConfig, start_frame: startAt === "current" ? getCurrentFrame() : 0 } }),
      });
      if (!auto) setPlaying(false);
      setJob(res.job);
      if (["completed", "cancelled"].includes(res.job.status)) note("INFO", `This video was already ${res.job.status === "completed" ? "extracted" : "stopped"}. Detection boxes still show. Press Extract again to repeat the extraction.`);
      else note("INFO", `Extraction ${res.created ? "started" : "continues"}`);
    } catch (e) { note("ERROR", `Could not start: ${errorText(e)}`); }
    finally { setBusy(""); }
  };
  const control = async (action: "pause" | "resume" | "stop") => {
    if (!job) return;
    setBusy("job");
    try { setJob((await api<{ job: Job }>(`/api/jobs/${job.id}/${action}`, { method: "POST" })).job); }
    catch (e) { note("ERROR", `Could not ${action}: ${errorText(e)}`); }
    finally { setBusy(""); }
  };

  // AI mode: playing a video also extracts it. One attempt per press of Play; if the model is
  // still loading, the attempt waits for it.
  const autoTried = useRef(false);
  useEffect(() => {
    if (!playing) { autoTried.current = false; return; }
    if (mode !== "AI Mode" || !ready || busy || autoTried.current) return;
    autoTried.current = true;
    if (jobOnThisVideo && (status === "running" || status === "queued")) return;
    void startJob(true);
    // startJob reads the current settings when it runs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, mode, ready, busy, videoPath]);

  // In AI Mode, Play does this. A button is only needed to extract by hand or once more.
  const finishedHere = jobOnThisVideo && !!status && ["completed", "cancelled"].includes(status);
  const showStart = mode !== "AI Mode" || finishedHere;
  const resumable = status === "paused" || status === "failed";
  const pausable = status === "running" || status === "queued";
  const listed = videos.some((v) => v.path === videoPath);
  const stepButton = (d: number) => <Button key={d} variant="outline" size="sm" className="h-9 min-w-9 flex-1 px-2 tabular-nums" onClick={() => step(d)} disabled={!videoMeta} title={`${Math.abs(d)} ${Math.abs(d) === 1 ? "frame" : "frames"} ${d < 0 ? "back" : "forward"} (${STEP_KEYS[d]})`}>{d < 0 ? `\u2212${-d}` : `+${d}`}</Button>;

  return (
    <div className="space-y-4">
      <div id="video" className="flex flex-wrap items-center gap-2">
        <h1 className="sr-only">Workspace</h1>
        <Select aria-label="Video" value={videoPath} onChange={(e) => void openVideo(e.target.value)} disabled={!!busy} className="w-full max-w-sm font-medium">
          <option value="">{videos.length ? "Select a video" : "No videos in the input folder"}</option>
          {videoPath && !listed && <option value={videoPath}>{videoName}</option>}
          {videos.map((v) => <option key={v.path} value={v.path}>{v.name}</option>)}
        </Select>
        {videoMeta && <VideoDetails meta={videoMeta} path={videoPath} speed={speed} stats={stats} />}
        <Button variant="ghost" size="icon" aria-label="Refresh list" title="Look for new videos in the input folder" onClick={() => void loadVideos(false)} disabled={!!busy}><RefreshCw /></Button>
        <FileButton accept=".mkv,.mp4,.avi,.mov,.m4v,.webm,.ts,.m2ts" onFile={(f) => void uploadVideo(f)} disabled={!!busy}><Plus />Add video</FileButton>
        <Button variant="ghost" size="icon" aria-label="Remove video" title="Remove the selected video from the input folder" onClick={() => void removeVideo()} disabled={!!busy || !videos.some((v) => v.path === videoPath)}><Trash2 /></Button>
        <Segmented label="Mode" value={mode} options={MODES} onChange={setMode} className="ml-auto" />
      </div>

      {modelFailed && (
        <Notice tone="error" className="items-center" action={<div className="flex gap-2"><Button variant="outline" size="sm" onClick={() => void refreshModel(project)}>Check again</Button><Link href="/settings" className={buttonClass({ variant: "outline", size: "sm" })}>Settings</Link></div>}>
          <span className="font-semibold">The AI model could not be loaded.</span> {modelStatus?.error}
        </Notice>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Card className="self-start overflow-hidden">
          <div className="aspect-video max-h-[calc(100dvh-15.5rem)] min-h-60 w-full bg-black">
            {videoMeta && videoPath ? (
              <VideoPlayer
                key={videoPath} ref={player} path={videoPath} fps={fps} total={total} initialFrame={getCurrentFrame()}
                playing={playing} speed={speed}
                boxes={{ enabled: showOverlay && !!modelStatus?.loaded, confidence, classes: selectedClasses }}
                onFrame={setCurrentFrame} onPlayingChange={setPlaying} onStats={setStats} onPreview={setPreview} onDetectorDown={() => void refreshModel(project)}
              />
            ) : (
              <div className="flex h-full flex-col items-center justify-center gap-3 text-white/70">
                {health && !backendUp ? <><div>Backend not reachable at {health.base}</div><Button variant="outline" onClick={() => void refreshHealth()}>Retry</Button></> : busy === "open" ? "Opening video..." : "Open a video to begin"}
              </div>
            )}
          </div>

          <div className="player-controls space-y-3 px-4 pb-3 pt-2">
            <Timeline total={total} fps={fps} enabled={!!videoMeta} onSeek={seek} />
            <div className="controls">
              <div className="flex gap-2">
                <Select aria-label="Speed" title="Playback speed" className="w-20" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>{SPEEDS.map((s) => <option key={s} value={s}>{s}x</option>)}</Select>
                <Button variant="ghost" aria-pressed={showOverlay} title="Show detection boxes. Saved frames never contain them." onClick={() => setShowOverlay(!showOverlay)} className={cn("px-2.5", showOverlay && "bg-accent-soft text-accent-text hover:bg-accent-soft hover:text-accent-text")}><ScanSearch />Boxes</Button>
              </div>
              <div className="transport">
                <ButtonGroup label="Back">{[-50, -10, -1].map(stepButton)}</ButtonGroup>
                <Button onClick={() => setPlaying((p) => !p)} disabled={!videoMeta} title={playing ? "Pause (P)" : "Play (P)"} className="play w-24">{playing ? <Pause /> : <Play />}{playing ? "Pause" : "Play"}</Button>
                <ButtonGroup label="Forward">{[1, 10, 50].map(stepButton)}</ButtonGroup>
              </div>
              <Button variant="outline" onClick={() => void saveFrame()} disabled={!videoMeta || busy === "save"} title="Save the frame on screen (S)"><Camera />{busy === "save" ? "Saving..." : "Save frame"}</Button>
            </div>
          </div>
          <div className="flex min-h-10 flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t bg-inset px-4 py-1 text-[13px]">
            <div role="status" className={cn("flex min-w-0 items-center gap-1.5 [overflow-wrap:anywhere]", msg.level === "ERROR" ? "text-bad-text" : "text-ink-2")}>{msg.level === "ERROR" && <CircleAlert aria-hidden className="h-4 w-4 shrink-0" />}{msg.text}</div>
            <div className="ml-auto flex flex-wrap items-center gap-1.5"><PreviewBadge preview={preview} /><DetectionState status={modelStatus} on={showOverlay} offline={health?.ok === false} /><Shortcuts keys={SHORTCUTS} panelClass="bottom-full right-0 mb-2" /></div>
          </div>
        </Card>

        <Card className="self-start">
          <CardHeader><CardTitle>Extraction</CardTitle>{job && <JobStatus status={job.status} action={job.requested_action} />}</CardHeader>
          <CardContent className="space-y-4">
            {job && <JobSummary job={job} here={jobOnThisVideo} />}
            {backendUp && !videoPath && <p className="text-ink-2">Open a video first.</p>}
            {reasons.length > 0 && (
              <Notice tone={reasons.every((b) => b.wait) ? "info" : "warn"}>
                <span className="font-medium">{showStart ? "Extraction cannot start:" : "Extraction is waiting:"}</span>{" "}
                {reasons.map((b, i) => <span key={b.label}>{i > 0 && ", "}{b.href ? <Link href={b.href} className="underline">{b.label}</Link> : b.label}</span>)}
              </Notice>
            )}
            {blockers.length === 0 && !finishedHere && <p className="text-ink-2">{mode === "AI Mode" ? "Press Play. Detection and extraction of this video start by themselves." : "Start extraction goes through the whole video by itself. Save frame keeps only the frame on screen."}</p>}
            {(showStart || pausable || resumable || isActive(job)) && (
              <div className="flex flex-wrap gap-2">
                {showStart && !pausable && status !== "paused" && <Button className="flex-1" onClick={() => void startJob(false)} disabled={blockers.length > 0 || !!busy}>{finishedHere ? <RotateCcw /> : <Play />}{finishedHere ? "Extract again" : "Start extraction"}</Button>}
                {(pausable || resumable) && <Button variant="outline" className="flex-1" onClick={() => void control(resumable ? "resume" : "pause")} disabled={!!busy || !!job?.requested_action}>{resumable ? <Play /> : <Pause />}{resumable ? "Resume" : "Pause"}</Button>}
                {isActive(job) && <Button variant="danger" className="flex-1" onClick={() => void control("stop")} disabled={!!busy || job?.requested_action === "stop"}><Square />Stop</Button>}
              </div>
            )}
            <div className="divide-y border-t">
              {job && <JobDetails job={job} />}
              <Disclosure id="options" title="Options">
                <div className="space-y-3">
                  <Field label="Location or camera" hint="Stored with every saved frame."><Input value={locationGroup} onChange={(e) => setLocationGroup(e.target.value)} placeholder="cam01_dhaka" /></Field>
                  <Field label="Start from"><Select value={startAt} onChange={(e) => setStartAt(e.target.value as "beginning" | "current")}><option value="beginning">The beginning</option><option value="current">The frame on screen</option></Select></Field>
                  <Checkbox label="Follow the extraction" hint="While the video is paused, it shows the frame being checked." checked={followJob} onChange={(e) => setFollowJob(e.target.checked)} />
                </div>
              </Disclosure>
              <Disclosure id="folders" title="Folders">
                <div className="space-y-3">
                  <FolderField label="Input folder (videos)" value={folders.input} onSave={async (path) => { await saveFolder("input", path); await loadVideos(false); }} />
                  <FolderField label="Output folder (results)" value={folders.output} onSave={(path) => saveFolder("output", path)} />
                </div>
              </Disclosure>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
