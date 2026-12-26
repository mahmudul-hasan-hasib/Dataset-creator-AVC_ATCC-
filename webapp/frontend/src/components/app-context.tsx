"use client";
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, checkHealth, jobEventsUrl, type Health } from "@/lib/api";
import { usePoll } from "@/lib/use-poll";

export type Project = "AVC" | "ATCC";
export type Mode = "AI Mode" | "Manual Mode";
export type ModelStatus = {
  ok?: boolean; loaded?: boolean; loading?: boolean; project?: string; model_name?: string; model_path?: string;
  device?: string; device_label?: string; half?: boolean; model_hash_sha256?: string;
  classes?: string[]; names_map?: Record<string,string>; error?: string;
  configured_path?: string; resolved_path?: string; resolve_source?: string;
  hardware?: HardwareInfo; require_gpu?: boolean; allow_cpu_fallback?: boolean;
};
export type HardwareInfo = {
  torch_available?: boolean; torch_version?: string | null; torch_cuda_version?: string | null;
  cuda_available?: boolean; cuda_version?: string | null; device_count?: number; gpus?: {name:string; vram_total_bytes?:number|null; vram_free_gb?:number|null}[];
  gpu_name?: string | null; vram_total_bytes?: number | null; vram_free_bytes?: number | null; vram_total_gb?: number | null; vram_free_gb?: number | null;
  vram_allocated_bytes?: number | null; vram_reserved_bytes?: number | null; active_device?: string; selected_device_label?: string | null;
  nvidia_smi_gpus?: any[]; nvidia_driver_version?: string | null; opencv_cuda_devices?: number;
  diagnostics?: string[]; warning?: string | null; require_gpu?: boolean; allow_cpu_fallback?: boolean;
};
export type VideoMeta = { path: string; fps: number; frame_count: number; width: number; height: number; frame_count_estimated?: number };
export type JobStatus = "queued" | "running" | "paused" | "completed" | "failed" | "cancelled";
export type Job = {
  id: string; type: string; status: JobStatus; requested_action?: "pause" | "stop" | null;
  video_name?: string | null; video_path?: string | null; current_frame: number; total_frames: number;
  scanned_frames: number; saved_frames: number; vehicles_extracted: number; duplicates_skipped: number;
  low_conf_saved: number; rare_class_saved: number; progress: number; processing_fps?: number | null; eta_sec?: number | null;
  skip_counts: Record<string, number>; class_counts: Record<string, number>; class_frames: Record<string, number>;
  detections_found: number; output_dir?: string | null; total_videos?: number; completed_videos?: number;
  error?: string | null; last_reason?: string | null; config: Record<string, unknown>;
};
/** Fill every field the UI reads, whatever the backend version sent. */
function toJob(raw: (Partial<Job> & { id?: string }) | null | undefined): Job | null {
  if (!raw?.id) return null;
  return {
    ...raw, id: raw.id, type: raw.type ?? "single_video", status: raw.status ?? "queued",
    current_frame: raw.current_frame ?? 0, total_frames: raw.total_frames ?? 0, scanned_frames: raw.scanned_frames ?? 0,
    saved_frames: raw.saved_frames ?? 0, vehicles_extracted: raw.vehicles_extracted ?? 0, duplicates_skipped: raw.duplicates_skipped ?? 0,
    low_conf_saved: raw.low_conf_saved ?? 0, rare_class_saved: raw.rare_class_saved ?? 0, progress: Number(raw.progress ?? 0),
    detections_found: raw.detections_found ?? 0, skip_counts: raw.skip_counts ?? {}, class_counts: raw.class_counts ?? {}, class_frames: raw.class_frames ?? {}, config: raw.config ?? {},
  };
}
const num = (value: unknown, fallback: number) => (value != null && value !== "" && Number.isFinite(Number(value)) ? Number(value) : fallback);
const bool = (value: unknown, fallback: boolean) => (typeof value === "boolean" ? value : fallback);
const record = <T,>(value: unknown): Record<string, T> => (value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, T>) : {});

/** What the backend last said about a job that is not running, unless its status says the same. */
export const jobNews = (job: Job) => (job.status !== "running" && job.last_reason && job.last_reason.toLowerCase() !== job.status ? job.last_reason : "");
export const isActive = (job: Job | null) => !!job && ["queued", "running", "paused"].includes(job.status);
export type Folders = { input: string; output: string };
export type LogEntry = { ts: number; level: string; message: string; job_id?: string };


type Ctx = {
  project: Project; setProject: (p: Project) => void;
  mode: Mode; setMode: (m: Mode) => void;
  modelStatus: ModelStatus | null; setModelStatus: React.Dispatch<React.SetStateAction<ModelStatus | null>>;
  hardware: HardwareInfo | null; refreshHardware: () => Promise<void>;
  classes: string[]; setClasses: React.Dispatch<React.SetStateAction<string[]>>;
  selectedClasses: string[]; setSelectedClasses: (names: string[]) => void;
  videoPath: string; setVideoPath: (s: string) => void;
  videoName: string; setVideoName: (s: string) => void;
  locationGroup: string; setLocationGroup: (s: string) => void;
  /** Folders in use. Saving one validates it on the backend; an empty path restores the default. */
  folders: Folders; saveFolder: (kind: keyof Folders, path: string) => Promise<void>;
  health: Health | null; refreshHealth: () => Promise<unknown>;
  /** Extraction settings as the backend expects them; used to save, start and update jobs. */
  extractionConfig: Record<string, unknown>;
  videoMeta: VideoMeta | null; setVideoMeta: React.Dispatch<React.SetStateAction<VideoMeta | null>>;
  confidence: number; setConfidence: React.Dispatch<React.SetStateAction<number>>;
  blurThreshold: number; setBlurThreshold: React.Dispatch<React.SetStateAction<number>>;
  frameStep: number; setFrameStep: React.Dispatch<React.SetStateAction<number>>;
  minVehicleCount: number; setMinVehicleCount: React.Dispatch<React.SetStateAction<number>>;
  cooldownGap: number; setCooldownGap: React.Dispatch<React.SetStateAction<number>>;
  speed: number; setSpeed: React.Dispatch<React.SetStateAction<number>>;
  dedupEnabled: boolean; setDedupEnabled: React.Dispatch<React.SetStateAction<boolean>>;
  dedupThreshold: number; setDedupThreshold: React.Dispatch<React.SetStateAction<number>>;
  activeLearning: boolean; setActiveLearning: React.Dispatch<React.SetStateAction<boolean>>;
  lowConfMin: number; setLowConfMin: React.Dispatch<React.SetStateAction<number>>;
  lowConfMax: number; setLowConfMax: React.Dispatch<React.SetStateAction<number>>;
  rareBoost: boolean; setRareBoost: React.Dispatch<React.SetStateAction<boolean>>;
  perClassCaps: Record<string, number>; setPerClassCaps: React.Dispatch<React.SetStateAction<Record<string, number>>>;
  exportCoco: boolean; setExportCoco: React.Dispatch<React.SetStateAction<boolean>>;
  showOverlay: boolean; setShowOverlay: React.Dispatch<React.SetStateAction<boolean>>;
  job: Job | null; setJob: (job: Partial<Job> | null | undefined) => void;
  logs: LogEntry[]; setLogs: React.Dispatch<React.SetStateAction<LogEntry[]>>;
  refreshModel: (p?: Project) => Promise<unknown>;
};

const AppContext = createContext<Ctx | null>(null);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [project, setProjectState] = useState<Project>("AVC");
  const [mode, setMode] = useState<Mode>("AI Mode");
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [hardware, setHardware] = useState<HardwareInfo | null>(null);
  const [classes, setClasses] = useState<string[]>([]);
  const [selectedClasses, setSelectedState] = useState<string[]>([]);
  const selectionByProject = useRef<Record<string, string[]>>({});
  const [videoPath, setVideoPath] = useState("");
  const [videoName, setVideoName] = useState("");
  const [locationGroup, setLocationGroup] = useState("default");
  const [folders, setFolders] = useState<Folders>({ input: "", output: "" });
  const saveFolder = useCallback(async (kind: keyof Folders, path: string) => {
    const r = await api<{ folders: Folders }>("/api/config", { method: "POST", body: JSON.stringify({ [`${kind}_root`]: path.trim() }) });
    setFolders(r.folders);
  }, []);
  const [health, setHealth] = useState<Health | null>(null);
  const [videoMeta, setVideoMeta] = useState<VideoMeta | null>(null);
  const [confidence, setConfidence] = useState(0.35);
  const [blurThreshold, setBlurThreshold] = useState(100);
  const [frameStep, setFrameStep] = useState(5);
  const [minVehicleCount, setMinVehicleCount] = useState(1);
  const [cooldownGap, setCooldownGap] = useState(30);
  const [speed, setSpeed] = useState(1);
  const [dedupEnabled, setDedupEnabled] = useState(true);
  const [dedupThreshold, setDedupThreshold] = useState(5);
  const [activeLearning, setActiveLearning] = useState(true);
  const [lowConfMin, setLowConfMin] = useState(0.25);
  const [lowConfMax, setLowConfMax] = useState(0.50);
  const [rareBoost, setRareBoost] = useState(true);
  const [perClassCaps, setPerClassCaps] = useState<Record<string, number>>({});
  const [exportCoco, setExportCoco] = useState(false);
  const [showOverlay, setShowOverlay] = useState(true);
  const [job, setJobState] = useState<Job | null>(null);
  const setJob = useCallback((next: Partial<Job> | null | undefined) => setJobState(toJob(next)), []);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const modelStatusRequest = useRef(0);
  const projectSelectionVersion = useRef(0);
  const activeProject = useRef<Project>("AVC");

  const refreshHardware = async () => {
    try {
      const response = await api<HardwareInfo>("/api/system/hardware");
      setHardware((current) => current?.cuda_available && !response.cuda_available
        ? current
        : { ...current, ...response, gpus: response.gpus?.length ? response.gpus : current?.gpus });
    } catch (e:any) {
      setLogs((current) => [...current.slice(-999), {
        ts: Date.now() / 1000,
        level: "WARNING",
        message: `Failed to refresh hardware status: ${e.message || e}`,
      }]);
    }
  };

  const refreshModel = async (p: Project = project) => {
    const requestId = ++modelStatusRequest.current;
    try {
      const res = await api<ModelStatus>(`/api/model/status?project=${p}`);
      if (requestId !== modelStatusRequest.current) return;
      setModelStatus(res);
      const modelHardware = res.hardware;
      if (modelHardware) {
        setHardware((current) => current?.cuda_available && !modelHardware.cuda_available
          ? current
          : { ...current, ...modelHardware, gpus: modelHardware.gpus?.length ? modelHardware.gpus : current?.gpus });
      }
      // Only the loaded model defines the classes; keep the user's selection for this project.
      const names = res.classes ?? [];
      const saved = selectionByProject.current[p];
      setClasses(names);
      setSelectedState(saved ? names.filter((c) => saved.includes(c)) : names);
    } catch (e: any) {
      if (requestId !== modelStatusRequest.current) return;
      setLogs((current) => [...current.slice(-999), {
        ts: Date.now() / 1000,
        level: "WARNING",
        message: `Failed to refresh ${p} model status: ${e.message || e}`,
      }]);
    }
  };

  const setSelectedClasses = useCallback((names: string[]) => {
    selectionByProject.current[activeProject.current] = names;
    setSelectedState(names);
  }, []);

  const refreshHealth = useCallback(async (signal?: AbortSignal) => {
    const next = await checkHealth(signal);
    setHealth(next);
    return next.ok;
  }, []);
  usePoll(refreshHealth, { enabled: true, interval: 10000 });
  const backendUp = health?.ok === true;

  const setProject = (p: Project) => {
    projectSelectionVersion.current += 1;
    activeProject.current = p;
    setProjectState(p);
    setModelStatus((current) => current?.project === p ? current : null);
    void refreshModel(p);
  };

  const extractionConfig = useMemo(() => ({
    confidence, blur_threshold: blurThreshold, frame_step: frameStep, min_vehicle_count: minVehicleCount, cooldown_gap: cooldownGap,
    export_coco: exportCoco, dedup_enabled: dedupEnabled, dedup_threshold: dedupThreshold, active_learning_enabled: activeLearning,
    low_conf_min: lowConfMin, low_conf_max: lowConfMax, rare_class_boost: rareBoost, per_class_caps: perClassCaps,
    selected_classes: selectedClasses,
  }), [confidence, blurThreshold, frameStep, minVehicleCount, cooldownGap, exportCoco, dedupEnabled, dedupThreshold, activeLearning, lowConfMin, lowConfMax, rareBoost, perClassCaps, selectedClasses]);

  // Runs on first contact with the backend, and again if that attempt failed.
  const configLoaded = useRef(false);
  useEffect(() => {
    if (!backendUp || configLoaded.current) return;
    configLoaded.current = true;
    const selectionVersionAtStart = projectSelectionVersion.current;
    void refreshHardware();
    void (async () => {
      let initialProject: Project = "AVC";
      try {
        const response = await api<any>("/api/config");
        const cfg = response.config || {};
        setConfidence((v) => num(cfg.confidence, v));
        setBlurThreshold((v) => num(cfg.blur_threshold, v));
        setFrameStep((v) => num(cfg.frame_step, v));
        setMinVehicleCount((v) => num(cfg.min_vehicle_count, v));
        setCooldownGap((v) => num(cfg.cooldown_gap, v));
        setDedupEnabled((v) => bool(cfg.dedup_enabled, v));
        setDedupThreshold((v) => num(cfg.dedup_threshold, v));
        setActiveLearning((v) => bool(cfg.active_learning_enabled, v));
        setLowConfMin((v) => num(cfg.low_conf_min, v));
        setLowConfMax((v) => num(cfg.low_conf_max, v));
        setRareBoost((v) => bool(cfg.rare_class_boost, v));
        setExportCoco((v) => bool(cfg.export_coco, v));
        setPerClassCaps(record<number>(cfg.per_class_caps));
        if (response.folders) setFolders(response.folders);
        selectionByProject.current = { ...record<string[]>(cfg.selected_classes_by_project), ...selectionByProject.current };
        initialProject = cfg.last_project === "ATCC" ? "ATCC" : "AVC";
        if (projectSelectionVersion.current === selectionVersionAtStart) {
          activeProject.current = initialProject;
          setProjectState(initialProject);
        }
      } catch (e: any) {
        configLoaded.current = false;
        setLogs((current) => [...current.slice(-999), {
          ts: Date.now() / 1000,
          level: "ERROR",
          message: `Failed to load app configuration: ${e.message || e}`,
        }]);
      }
      await refreshModel(activeProject.current);
    })();
  }, [backendUp]);

  // The backend loads the model in the background; follow it until it is done.
  // After a failure keep asking: the backend tries again when memory was the problem.
  usePoll(() => refreshModel(activeProject.current), { enabled: backendUp && !!modelStatus && !modelStatus.loaded, interval: modelStatus?.loading ? 1500 : 10000 });

  // Restore the active (or latest) job after a page load; the backend owns its state.
  const [restored, setRestored] = useState(false);
  usePoll(async (signal) => {
    const r = await api<{ job: Job | null }>("/api/jobs/current", { signal });
    setJobState((current) => current ?? toJob(r.job));
    setRestored(true);
  }, { enabled: backendUp && !restored, interval: 2000 });

  // Live updates: one event stream, only while a job is active. The browser's own retry is
  // replaced by one with backoff, and polling covers the time the stream is down.
  const jobId = job?.id;
  const active = isActive(job);
  const [streaming, setStreaming] = useState(false);
  useEffect(() => {
    if (!jobId) return;
    const addLogs = (incoming: LogEntry[]) => setLogs((prev) => {
      const key = (l: LogEntry) => `${l.ts}-${l.level}-${l.message}`;
      const seen = new Set(prev.map(key));
      return [...prev, ...incoming.filter((l) => l && !seen.has(key(l)))].slice(-1000);
    });
    if (!active) {
      const abort = new AbortController();
      api<{ logs: LogEntry[] }>(`/api/jobs/${jobId}/logs`, { signal: abort.signal }).then((r) => addLogs(r.logs ?? [])).catch(() => undefined);
      return () => abort.abort();
    }
    let source: EventSource | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = 1000;
    const connect = () => {
      source = new EventSource(jobEventsUrl(jobId));
      source.onopen = () => { delay = 1000; setStreaming(true); };
      source.onerror = () => {
        source?.close();
        setStreaming(false);
        timer = setTimeout(connect, delay);
        delay = Math.min(30000, delay * 2);
      };
      source.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data);
          if (message.type === "snapshot") {
            const next = toJob(message.data?.job);
            if (next) setJobState(next);
            addLogs(message.data?.logs ?? []);
          } else if (message.type === "job") {
            const next = toJob(message.data);
            if (next) setJobState(next);
          } else if (message.type === "log" && message.data) {
            setLogs((prev) => [...prev.slice(-999), message.data]);
          }
        } catch {
          // ignore one malformed event; the next snapshot corrects the state
        }
      };
    };
    connect();
    return () => { source?.close(); clearTimeout(timer); setStreaming(false); };
  }, [jobId, active]);

  usePoll(async (signal) => {
    const next = toJob((await api<{ job: Job }>(`/api/jobs/${jobId}`, { signal })).job);
    if (next) setJobState((current) => (current?.id === next.id ? next : current));
  }, { enabled: active && !streaming, interval: 3000, key: jobId });

  const value = useMemo(() => ({
    project, setProject, mode, setMode, modelStatus, setModelStatus, hardware, refreshHardware,
    classes, setClasses, selectedClasses, setSelectedClasses, videoPath, setVideoPath, videoName, setVideoName,
    locationGroup, setLocationGroup, folders, saveFolder, health, refreshHealth: () => refreshHealth(), extractionConfig, videoMeta, setVideoMeta,
    confidence, setConfidence, blurThreshold, setBlurThreshold, frameStep, setFrameStep, minVehicleCount, setMinVehicleCount,
    cooldownGap, setCooldownGap, speed, setSpeed, dedupEnabled, setDedupEnabled, dedupThreshold, setDedupThreshold,
    activeLearning, setActiveLearning, lowConfMin, setLowConfMin, lowConfMax, setLowConfMax, rareBoost, setRareBoost,
    perClassCaps, setPerClassCaps, exportCoco, setExportCoco, showOverlay, setShowOverlay, job, setJob, logs, setLogs, refreshModel,
  }), [project, mode, modelStatus, hardware, classes, selectedClasses, videoPath, videoName, locationGroup, folders, saveFolder, health, extractionConfig, videoMeta, confidence, blurThreshold, frameStep, minVehicleCount, cooldownGap, speed, dedupEnabled, dedupThreshold, activeLearning, lowConfMin, lowConfMax, rareBoost, perClassCaps, exportCoco, showOverlay, job, logs]);

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useApp must be used within AppProvider");
  return ctx;
}


