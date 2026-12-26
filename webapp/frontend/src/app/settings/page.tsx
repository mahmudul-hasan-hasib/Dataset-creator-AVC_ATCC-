"use client";
import { Suspense, useEffect, useMemo, useState } from "react";
import { RefreshCw, Upload } from "lucide-react";
import { isActive, useApp } from "@/components/app-context";
import { api, apiForm } from "@/lib/api";
import { useTab } from "@/lib/use-tab";
import { Badge } from "@/components/ui/badge";
import { Button, FileButton } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Disclosure } from "@/components/ui/disclosure";
import { Checkbox, Field, Input } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { PageHeader, Row } from "@/components/ui/page-header";
import { Tabs } from "@/components/ui/tabs";

const TABS = [{ value: "model", label: "Model" }, { value: "extraction", label: "Extraction" }, { value: "classes", label: "Classes" }, { value: "logs", label: "Logs" }] as const;
const TAB_NAMES = TABS.map((t) => t.value);

export default function SettingsPage() {
  return <Suspense><Settings /></Suspense>;
}

function Settings() {
  const [tab, setTab] = useTab(TAB_NAMES);
  const {
    project, modelStatus, refreshModel, classes, selectedClasses, setSelectedClasses,
    confidence, setConfidence, blurThreshold, setBlurThreshold, frameStep, setFrameStep,
    minVehicleCount, setMinVehicleCount, cooldownGap, setCooldownGap,
    exportCoco, setExportCoco, job, setJob, setLogs, logs,
    hardware, dedupEnabled, setDedupEnabled, dedupThreshold, setDedupThreshold, activeLearning, setActiveLearning,
    extractionConfig, lowConfMin, setLowConfMin, lowConfMax, setLowConfMax, rareBoost, setRareBoost, perClassCaps, setPerClassCaps
  } = useApp();
  const [modelPath, setModelPath] = useState("");
  const [requireGpu, setRequireGpu] = useState(modelStatus?.require_gpu ?? true);
  const [allowCpuFallback, setAllowCpuFallback] = useState(modelStatus?.allow_cpu_fallback ?? false);
  const [loading, setLoading] = useState(false);
  const [q, setQ] = useState("");
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    if (!modelStatus) return;
    setRequireGpu(modelStatus.require_gpu ?? true);
    setAllowCpuFallback(modelStatus.allow_cpu_fallback ?? false);
  }, [modelStatus?.require_gpu, modelStatus?.allow_cpu_fallback]);

  const filteredLogs = useMemo(() => { const needle=q.trim().toLowerCase(); const items=[...logs].reverse(); return needle ? items.filter(l=>`${l.level} ${l.message}`.toLowerCase().includes(needle)) : items; }, [logs,q]);
  const loadModel = async (path?: string) => {
    setLoading(true); setNotice(null);
    try {
      const res = await api<any>("/api/model/load", { method: "POST", body: JSON.stringify({ project, model_path: path ?? modelPath, require_gpu: requireGpu, allow_cpu_fallback: allowCpuFallback }), timeoutMs: 120000 }); // the first load takes long
      await refreshModel(project);
      setLogs(l => [...l, { ts: Date.now()/1000, level: res.ok?"INFO":"ERROR", message: res.ok ? `Loaded model ${res.model_name} (${res.device_label || res.device})` : `Model load failed: ${res.error}` }]);
      setNotice(res.ok ? { ok: true, text: `Loaded ${res.model_name}.` } : { ok: false, text: res.error || "The model could not be loaded" });
    } catch (e: any) { setNotice({ ok: false, text: e.message || String(e) }); }
    finally { setLoading(false); }
  };
  const uploadModel = async (file: File) => {
    setNotice(null);
    try { const form = new FormData(); form.append("file", file); const res = await apiForm<any>(`/api/model/upload?project=${project}`, form); setModelPath(res.path); await loadModel(res.path); }
    catch (e: any) { setNotice({ ok: false, text: e.message || String(e) }); }
  };
  const run = async (work: () => Promise<unknown>, done: string) => {
    try { await work(); setNotice({ ok: true, text: done }); setLogs(l => [...l, { ts: Date.now()/1000, level: "INFO", message: done }]); }
    catch (e: any) { const text = e.message || String(e); setNotice({ ok: false, text }); setLogs(l => [...l, { ts: Date.now()/1000, level: "ERROR", message: text }]); }
  };
  const saveConfig = () => run(() => api("/api/config", { method: "POST", body: JSON.stringify({
    ...extractionConfig, last_project: project, selected_classes_by_project: { [project]: selectedClasses }, require_gpu: requireGpu, allow_cpu_fallback: allowCpuFallback,
    ...(modelPath || modelStatus?.model_path ? { [project === "AVC" ? "avc_model_path" : "atcc_model_path"]: modelStatus?.model_path || modelPath } : {}),
  }) }), "Settings saved. They apply to the next job.");
  const applyToRunningJob = () => run(async () => { const r = await api<any>(`/api/jobs/${job?.id}/config`, { method:"POST", body: JSON.stringify(extractionConfig) }); setJob(r.job); }, "Settings applied to the current job.");
  const toggleClass = (name: string) => setSelectedClasses(selectedClasses.includes(name) ? selectedClasses.filter(c => c !== name) : [...selectedClasses, name]);

  const running = isActive(job);

  return (
    <div className="max-w-5xl space-y-5">
      <PageHeader title="Settings" tabs={<Tabs label="Settings" value={tab} options={TABS} onChange={(t) => { setNotice(null); setTab(t); }} />}>
        {tab !== "logs" && <>{running && <Button variant="outline" onClick={()=>void applyToRunningJob()} title="Changes the extraction settings of the job that is running now">Apply to current job</Button>}
        <Button onClick={()=>void saveConfig()}>Save settings</Button></>}
      </PageHeader>
      {notice && <Notice tone={notice.ok ? "success" : "error"}>{notice.text}</Notice>}

      {tab === "model" && (
        <Card>
          <CardHeader>
            <CardTitle>Detection model for {project}</CardTitle>
            <div className="flex items-center gap-2">
              <Badge tone={modelStatus?.loaded ? "green" : modelStatus?.loading || !modelStatus ? "blue" : "red"}>{modelStatus?.loaded ? "Loaded" : modelStatus?.loading || !modelStatus ? "Loading" : "Not loaded"}</Badge>
              <Button variant="ghost" size="sm" onClick={()=>void refreshModel(project)}><RefreshCw />Refresh</Button>
            </div>
          </CardHeader>
          <CardContent className="space-y-5">
            <p className="text-ink-2">{modelStatus?.model_name ? <><span className="font-medium text-ink">{modelStatus.model_name}</span>{modelStatus.loaded && ` on ${modelStatus.device_label || modelStatus.device}`}</> : "No model file was found."}</p>
            {modelStatus?.error && <Notice tone="error">{modelStatus.error}</Notice>}
            {hardware?.diagnostics?.map((d) => <Notice key={d} tone="warn">{d}</Notice>)}
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Model file (.pt)" className="min-w-[min(16rem,100%)] flex-1"><Input placeholder="Leave empty to find it automatically" value={modelPath} onChange={e=>setModelPath(e.target.value)} /></Field>
              <Button variant="outline" onClick={()=>void loadModel()} disabled={loading}>{loading ? "Loading..." : "Load"}</Button>
              <FileButton accept=".pt" onFile={(f)=>void uploadModel(f)} disabled={loading}><Upload />Upload</FileButton>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Checkbox label="Require an NVIDIA GPU" hint="Recommended. Extraction does not start without one." checked={requireGpu} onChange={e=>setRequireGpu(e.target.checked)} />
              <Checkbox label="Allow the CPU" hint="Very slow. For testing only." checked={allowCpuFallback} onChange={e=>setAllowCpuFallback(e.target.checked)} />
            </div>
            <Disclosure id="tech" title="Technical details" className="border-t pt-1">
              <Row label="Configured file" value={modelStatus?.configured_path || "-"} wrap />
              <Row label="File in use" value={modelStatus?.resolved_path || "-"} wrap />
              <Row label="Found through" value={modelStatus?.resolve_source || "-"} />
              <Row label="Device" value={modelStatus?.device_label ? `${modelStatus.device_label} (${modelStatus.device})` : "-"} />
              <Row label="CUDA" value={hardware?.cuda_available ? `Available (${hardware?.gpus?.[0]?.name || "GPU"})` : "Not available"} />
              <Row label="Graphics memory" value={hardware?.vram_total_gb ? `${hardware.vram_free_gb ?? "-"} GB free of ${hardware.vram_total_gb} GB` : "-"} />
              <Row label="PyTorch" value={[hardware?.torch_version, hardware?.torch_cuda_version && `CUDA ${hardware.torch_cuda_version}`].filter(Boolean).join(", ") || "-"} />
              {hardware?.nvidia_smi_gpus?.length ? <Row label="nvidia-smi" value={hardware.nvidia_smi_gpus.map((g:any)=>`${g.name} (${Math.round((g.vram_total_mb||0)/1024)} GB)`).join(", ")} wrap /> : null}
            </Disclosure>
          </CardContent>
        </Card>
      )}

      {tab === "extraction" && <>
        <Card>
          <CardHeader><CardTitle>Which frames are saved</CardTitle></CardHeader>
          <CardContent className="grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
            <Num label="Confidence" hint="0.01 to 1. How sure the model must be. Lower finds more." value={confidence} step={0.01} min={0.01} max={1} onChange={setConfidence} />
            <Num label="Min vehicles" hint="Frames with fewer are skipped." value={minVehicleCount} step={1} min={1} max={100} onChange={setMinVehicleCount} />
            <Num label="Blur threshold" hint="Sharpness a frame must reach. Lower keeps more, 0 keeps all." value={blurThreshold} step={1} min={0} max={10000} onChange={setBlurThreshold} />
            <Num label="Frame step" hint="Checks every Nth frame. Higher is faster." value={frameStep} step={1} min={1} max={10000} onChange={setFrameStep} />
          </CardContent>
        </Card>
        <div className="grid grid-cols-1 items-start gap-5 md:grid-cols-2">
          <Card>
            <CardHeader><CardTitle>Avoid similar frames</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              <Num label="Cooldown" hint="Frames to wait after a saved one." value={cooldownGap} step={1} min={0} max={100000} onChange={setCooldownGap} />
              <Checkbox label="Skip near-duplicates" hint="Compares each frame with those already saved." checked={dedupEnabled} onChange={e=>setDedupEnabled(e.target.checked)} />
              <Num label="Duplicate distance" hint="0 to 64. Lower keeps more frames that look alike." value={dedupThreshold} step={1} min={0} max={64} onChange={setDedupThreshold} disabled={!dedupEnabled} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Extra frames for training</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              <Checkbox label="Save frames the model is unsure about" hint="They show what the model still has to learn." checked={activeLearning} onChange={e=>setActiveLearning(e.target.checked)} />
              <div className="grid grid-cols-2 gap-3">
                <Num label="Unsure from" value={lowConfMin} step={0.01} min={0.01} max={1} onChange={setLowConfMin} disabled={!activeLearning} />
                <Num label="Unsure up to" value={lowConfMax} step={0.01} min={0.01} max={1} onChange={setLowConfMax} disabled={!activeLearning} />
              </div>
              <Checkbox label="Save rare classes more often" hint="They wait for a shorter cooldown." checked={rareBoost} onChange={e=>setRareBoost(e.target.checked)} />
            </CardContent>
          </Card>
        </div>
        <Card>
          <CardHeader><CardTitle>Files</CardTitle></CardHeader>
          <CardContent><Checkbox label="Also write COCO annotations" hint="YOLO labels and data.yaml are always written. The input and output folders are set in Workspace." checked={exportCoco} onChange={e=>setExportCoco(e.target.checked)} /></CardContent>
        </Card>
      </>}

      {tab === "classes" && (
        <Card>
          <CardHeader>
            <div><CardTitle>Vehicle classes</CardTitle><p className="text-ink-3">{selectedClasses.length} of {classes.length} selected. Frames without a selected class are not saved.</p></div>
            <div className="flex gap-2"><Button variant="outline" size="sm" onClick={()=>setSelectedClasses([...classes])}>All</Button><Button variant="outline" size="sm" onClick={()=>setSelectedClasses([])}>None</Button></div>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 gap-x-8 md:grid-cols-2">
              {classes.map((c) => (
                <div key={c} className="flex items-center gap-3 border-t py-2">
                  <Checkbox className="min-w-0 flex-1" label={c} checked={selectedClasses.includes(c)} onChange={()=>toggleClass(c)} />
                  <Input type="number" min={0} aria-label={`Limit for ${c}`} title="At most this many saved frames per video" placeholder="No limit" className="h-8 w-24" value={perClassCaps[c] || ""} onChange={(e)=>setPerClassCaps({...perClassCaps, [c]: Number(e.target.value)})} />
                </div>
              ))}
            </div>
            <p className="border-t pt-3 text-ink-3">{classes.length ? "The limit is the most saved frames per video that may contain the class." : "The classes appear when the model is loaded."}</p>
          </CardContent>
        </Card>
      )}

      {tab === "logs" && (
        <Card>
          <CardHeader>
            <CardTitle>Log{job?.video_name ? <span className="ml-2 text-sm font-normal text-ink-3">{job.video_name}</span> : null}</CardTitle>
            <div className="flex min-w-0 gap-2"><Input aria-label="Filter the log" placeholder="Filter" className="w-56 min-w-0" value={q} onChange={e=>setQ(e.target.value)} /><Button variant="outline" onClick={()=>setLogs([])} title="Empties this list only. Nothing is deleted on the server.">Clear</Button></div>
          </CardHeader>
          <div className="max-h-[65dvh] min-h-40 divide-y overflow-auto border-t font-mono text-xs leading-relaxed">
            {filteredLogs.length === 0 && <p className="px-4 py-3 font-sans text-sm text-ink-3">{logs.length ? "Nothing matches the filter." : "No entries yet."}</p>}
            {filteredLogs.map((l, i) => (
              <div key={`${l.ts}-${i}`} className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 px-4 py-1.5 sm:grid-cols-[auto_4.5rem_minmax(0,1fr)]"><span className="text-ink-3" title={new Date(l.ts * 1000).toLocaleString()}>{new Date(l.ts * 1000).toLocaleTimeString()}</span><span className={levelColor(l.level)}>{l.level}</span><span className="col-span-2 whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere] sm:col-span-1">{l.message}</span></div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}

function Num({ label, hint, value, onChange, ...limits }: { label: string; hint?: string; value: number; onChange: (n: number) => void; step: number; min: number; max: number; disabled?: boolean }) {
  return <Field label={label} hint={hint}><Input type="number" value={value} {...limits} onChange={(e) => onChange(Number(e.target.value))} /></Field>;
}
function levelColor(level: string) {
  const l = level.toUpperCase();
  if (l === "ERROR") return "text-bad-text";
  if (l === "WARNING" || l === "WARN") return "text-warn-text";
  if (l === "SAVED" || l === "SUCCESS" || l === "MANUAL") return "text-good-text";
  return "text-accent-text";
}
