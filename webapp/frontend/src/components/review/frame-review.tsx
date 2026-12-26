"use client";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronLeft, ChevronRight, CircleCheck, CircleDashed, CircleX, Plus, Trash2, X } from "lucide-react";
import type { User } from "@/components/auth-context";
import { errorText, type Task } from "./types";
import { api, frameImageUrl } from "@/lib/api";
import { placeLabel } from "@/lib/box-labels";
import { cn } from "@/lib/utils";
import { Shortcuts } from "@/components/shortcuts";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Disclosure } from "@/components/ui/disclosure";
import { Field, Input, Select } from "@/components/ui/input";
import { Notice } from "@/components/ui/notice";
import { Segmented } from "@/components/ui/tabs";

type Det = { class_id:number; class_name:string; conf:number; xyxy:[number,number,number,number]; matched?:boolean };

type ClassName = { id: number; name: string };
const STATUSES = [{ value: "pending_review", label: "Pending" }, { value: "accepted", label: "Accepted" }, { value: "rejected", label: "Rejected" }, { value: "", label: "All" }] as const;
const ORIGIN: Record<string, string> = { manual_override: "Saved by hand", ai_standard: "Found by the AI", ai_low_confidence: "Low confidence", ai_rare_class: "Rare class" };
const TOOLS = [{ value: "select", label: "Select", title: "Click a box to select it, drag to move it" }, { value: "draw", label: "Draw", title: "Drag over a vehicle to draw a box" }] as const;
const SHORTCUTS: [string[], string][] = [[["A"], "Accept"], [["R"], "Reject"], [["\u2190", "\u2192"], "Previous or next frame"], [["Del"], "Delete the selected box"]];
const PAGE = 500;

/**
 * ``tasks`` and ``users`` add the admin's filters. A reviewer gets the frames of ``taskId``.
 * ``above`` is the height of what the page shows above; the picture takes what is left of the window.
 */
export function FrameReview({ project, taskId, tasks, users, above, onReviewed }: { project: string; taskId?: string; tasks?: Task[]; users?: User[]; above: string; onReviewed: () => void }) {
  const [classList, setClassList] = useState<ClassName[]>([]);
  const classes = useMemo(() => classList.map((c) => c.name), [classList]);
  const classIdForName = (name: string) => classList.find((c) => c.name.toLowerCase() === name.toLowerCase())?.id ?? -1;
  const [taskFilter, setTaskFilter] = useState(taskId ?? "");
  const [assignee, setAssignee] = useState("");
  const [saving, setSaving] = useState(false);
  const [frames, setFrames] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [frame, setFrame] = useState<any | null>(null);
  const [dets, setDets] = useState<Det[]>([]);
  const [status, setStatus] = useState<string>("pending_review");
  const [trigger, setTrigger] = useState<string>("");
  const [q, setQ] = useState("");
  const [mode, setMode] = useState<"select"|"draw">("select");
  const [activeIdx, setActiveIdx] = useState<number>(-1);
  const [newClass, setNewClass] = useState<string>("");
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const [imgWidth, setImgWidth] = useState(0);
  const dragRef = useRef<any>(null);

  const request = useRef(0);
  const refresh = async () => {
    const mine = ++request.current;
    const params = new URLSearchParams({ project, limit: String(PAGE) });
    if (status) params.set("status", status);
    if (trigger) params.set("capture_trigger", trigger);
    if (taskFilter) params.set("task_id", taskFilter);
    if (assignee) params.set("assignee", assignee);
    const items: any[] = (await api<any>(`/api/frames?${params}`)).frames || [];
    if (mine !== request.current) return; // the filters changed meanwhile
    setFrames(items);
    setSelectedId((current) => (items.some((x) => x.id === current) ? current : items[0]?.id || ""));
  };
  const [loadError, setLoadError] = useState("");
  const reload = () => refresh().then(() => setLoadError(""), (e) => setLoadError(errorText(e)));
  useEffect(() => { void reload(); }, [project, status, trigger, taskFilter, assignee]);
  useEffect(() => {
    api<{ classes: ClassName[] }>(`/api/classes?project=${project}`).then((r) => setClassList(r.classes), (e) => setLoadError(errorText(e)));
  }, [project]);
  useEffect(() => { if (classes.length && !classes.includes(newClass)) setNewClass(classes[0]); }, [classes]);

  useEffect(() => {
    setFrame(null); setDets([]); setActiveIdx(-1);
    if (!selectedId) return;
    const abort = new AbortController(); // a slow answer must not replace a newer frame
    api<any>(`/api/frames/${selectedId}`, { signal: abort.signal }).then(
      (r) => { setFrame(r.frame); setDets(r.frame.detections || []); },
      (e) => { if (!abort.signal.aborted) setLoadError(errorText(e)); });
    return () => abort.abort();
  }, [selectedId]);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!needle) return frames;
    return frames.filter(f => `${f.source_video} ${f.capture_trigger} ${f.review_status} ${f.location_group}`.toLowerCase().includes(needle));
  }, [frames, q]);

  const currentIndex = filtered.findIndex(f => f.id === selectedId);
  const go = (delta:number) => { if (!filtered.length) return; const idx = currentIndex < 0 ? 0 : currentIndex; const next = Math.max(0, Math.min(filtered.length-1, idx+delta)); setSelectedId(filtered[next].id); };

  const storeBoxes = async () => {
    const r = await api<any>(`/api/frames/${frame.id}/annotations`, { method: "POST", body: JSON.stringify({ detections: dets }) });
    setFrame(r.frame); setDets(r.frame.detections || []);
  };
  /** One save at a time: pressing A twice must not judge a frame nobody has looked at. */
  const run = async (work: () => Promise<void>) => {
    if (!frame || saving) return;
    setSaving(true);
    try { await work(); setLoadError(""); }
    catch (e) { setLoadError(errorText(e)); }
    finally { setSaving(false); }
  };
  const saveAnnotations = () => run(storeBoxes);
  const review = (nextStatus: "accepted" | "rejected") => run(async () => {
    const next = filtered[currentIndex + 1] ?? filtered[currentIndex - 1];
    await storeBoxes();
    await api(`/api/frames/${frame.id}/review`, { method: "POST", body: JSON.stringify({ status: nextStatus }) });
    if (next) setSelectedId(next.id);
    await refresh();
    onReviewed();
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName?.toLowerCase();
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      if (e.key.toLowerCase() === "a") { e.preventDefault(); void review("accepted"); }
      if (e.key.toLowerCase() === "r") { e.preventDefault(); void review("rejected"); }
      if (e.key === "ArrowLeft") { e.preventDefault(); go(-1); }
      if (e.key === "ArrowRight") { e.preventDefault(); go(1); }
      if (e.key === "Delete" || e.key === "Backspace") { if (activeIdx >= 0) { e.preventDefault(); setDets(ds => ds.filter((_,i)=>i!==activeIdx)); setActiveIdx(-1); } }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [frame, dets, activeIdx, filtered, currentIndex, saving]);

  // drawing
  const getScale = () => {
    const img = imgRef.current; const canvas = canvasRef.current;
    if (!img || !canvas) return { sx:1, sy:1, dw:img?.clientWidth||1, dh:img?.clientHeight||1 };
    const dw = img.clientWidth; const dh = img.clientHeight;
    const nw = img.naturalWidth || frame?.width || 1; const nh = img.naturalHeight || frame?.height || 1;
    return { sx: dw/nw, sy: dh/nh, dw, dh, nw, nh };
  };
  const toLocal = (e: React.MouseEvent) => {
    const rect = (e.target as HTMLCanvasElement).getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  };
  const pickBox = (x:number,y:number) => {
    const { sx, sy } = getScale();
    for (let i=dets.length-1;i>=0;i--) {
      const [x1,y1,x2,y2] = dets[i].xyxy;
      if (x>=x1*sx && x<=x2*sx && y>=y1*sy && y<=y2*sy) return i;
    }
    return -1;
  };
  const onMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const p = toLocal(e); const { sx, sy } = getScale();
    if (mode === "draw") {
      dragRef.current = { type:"draw", start:p };
      setActiveIdx(dets.length);
      setDets(ds => [...ds, { class_id: classIdForName(newClass), class_name: newClass, conf: 1.0, xyxy:[p.x/sx, p.y/sy, p.x/sx, p.y/sy] }]);
      return;
    }
    const idx = pickBox(p.x, p.y);
    setActiveIdx(idx);
    if (idx >= 0) {
      dragRef.current = { type:"move", start:p, orig: dets[idx].xyxy.slice() as any };
    }
  };
  const onMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const d = dragRef.current; if (!d) return;
    const p = toLocal(e); const { sx, sy, nw, nh } = getScale() as any;
    if (d.type === "draw") {
      setDets(ds => {
        const copy = ds.slice(); const last = copy[copy.length-1]; if (!last) return copy;
        const x1 = Math.min(d.start.x, p.x)/sx; const y1 = Math.min(d.start.y, p.y)/sy;
        const x2 = Math.max(d.start.x, p.x)/sx; const y2 = Math.max(d.start.y, p.y)/sy;
        last.xyxy = [clamp(x1,0,nw), clamp(y1,0,nh), clamp(x2,0,nw), clamp(y2,0,nh)];
        return copy;
      });
    } else if (d.type === "move" && activeIdx >= 0) {
      const dx = (p.x - d.start.x)/sx; const dy = (p.y - d.start.y)/sy;
      setDets(ds => {
        const copy = ds.slice(); const b = copy[activeIdx]; if (!b) return copy;
        const [x1,y1,x2,y2] = d.orig;
        b.xyxy = [clamp(x1+dx,0,nw), clamp(y1+dy,0,nh), clamp(x2+dx,0,nw), clamp(y2+dy,0,nh)];
        return copy;
      });
    }
  };
  const onMouseUp = () => {
    const d = dragRef.current; dragRef.current = null;
    if (d?.type === "draw") {
      setDets(ds => ds.filter(b => (b.xyxy[2]-b.xyxy[0]) > 2 && (b.xyxy[3]-b.xyxy[1]) > 2));
    }
  };

  // The picture changes size with the window and the menu; the boxes on top must follow.
  useEffect(() => {
    const img = imgRef.current; if (!img) return;
    const observer = new ResizeObserver(() => setImgWidth(img.clientWidth));
    observer.observe(img);
    return () => observer.disconnect();
  }, [frame?.id]);

  useEffect(() => {
    const canvas = canvasRef.current; const img = imgRef.current; if (!canvas || !img) return;
    const { dw, dh, sx, sy } = getScale() as any;
    canvas.width = Math.max(1, Math.floor(dw)); canvas.height = Math.max(1, Math.floor(dh));
    const ctx = canvas.getContext("2d"); if (!ctx) return;
    ctx.clearRect(0,0,canvas.width,canvas.height);
    const labels: Parameters<typeof placeLabel>[0] = [];
    dets.forEach((d, i) => {
      const [x1,y1,x2,y2] = d.xyxy; const color = i===activeIdx ? "#f7b500" : "#5cc0f5";
      ctx.strokeStyle = color; ctx.lineWidth = i===activeIdx ? 3 : 2;
      ctx.strokeRect(x1*sx, y1*sy, (x2-x1)*sx, (y2-y1)*sy);
      const label = `${d.class_name || 'obj'}`;
      ctx.font = "600 12px system-ui, sans-serif";
      const w = ctx.measureText(label).width + 8;
      const at = placeLabel(labels, { x: x1*sx, y: y1*sy }, w, 18, canvas.width);
      ctx.fillStyle = color; ctx.fillRect(at.x, at.y, w, 18);
      ctx.fillStyle = "#0b1020"; ctx.fillText(label, at.x+4, at.y+13);
    });
  }, [dets, activeIdx, frame, selectedId, imgWidth]);

  const updateActiveClass = (name: string) => { if (activeIdx < 0) return; setDets(ds => ds.map((d,i)=> i===activeIdx ? ({...d, class_name:name, class_id: classIdForName(name)}) : d)); };
  const addEmptyBox = () => { if (!frame) return; const w = frame.width||1000, h=frame.height||1000; setDets(ds => [...ds, {class_id: classIdForName(newClass), class_name:newClass, conf:1, xyxy:[w*0.25,h*0.25,w*0.45,h*0.45]}]); setActiveIdx(dets.length); };

  const moreFilters = [trigger, tasks && taskFilter, assignee].filter(Boolean).length;
  const deleteBox = () => { if (activeIdx >= 0) { setDets(ds=>ds.filter((_,i)=>i!==activeIdx)); setActiveIdx(-1); } };

  return (
    <div className="space-y-4" style={{ "--above": above } as React.CSSProperties}>
      {loadError && <Notice tone="error" className="items-center" action={<Button variant="outline" size="sm" onClick={() => void reload()}>Reload</Button>}>{loadError}</Notice>}
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
        <Card className="flex flex-col lg:max-h-[calc(100dvh-var(--above)-1.3rem)]">
          <div className="space-y-2 p-3 pb-1.5">
            <Segmented small label="Status" value={status} options={STATUSES} onChange={setStatus} />
            <Input type="search" aria-label="Search" placeholder="Search video or location" value={q} onChange={e=>setQ(e.target.value)} />
            <Disclosure id="frame-filters" title="More filters" summary={moreFilters ? `${moreFilters} on` : undefined}>
              <div className="space-y-2.5">
                <Field label="Saved because"><Select value={trigger} onChange={e=>setTrigger(e.target.value)}><option value="">Any reason</option>{Object.entries(ORIGIN).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</Select></Field>
                {tasks && <>
                  <Field label="Task"><Select value={taskFilter} onChange={e=>setTaskFilter(e.target.value)}><option value="">Any task</option>{tasks.map(t=><option key={t.id} value={t.id}>{t.title}</option>)}</Select></Field>
                  <Field label="Assigned to"><Select value={assignee} onChange={e=>setAssignee(e.target.value)}><option value="">Anyone</option><option value="none">Nobody</option>{users?.map(u=><option key={u.id} value={u.id}>{u.name}</option>)}</Select></Field>
                </>}
              </div>
            </Disclosure>
          </div>
          <div data-testid="frame-list" className="max-h-60 min-h-24 overflow-auto border-t lg:max-h-none">
            {filtered.map((f, i) => {
              const person = f.reviewer_name ? `Reviewed by ${f.reviewer_name}` : f.assignee_name ? `Assigned to ${f.assignee_name}` : "";
              return (
                <Fragment key={f.id}>
                  {f.source_video !== filtered[i - 1]?.source_video && <div className="sticky top-0 z-10 truncate border-b bg-inset px-3 py-1.5 text-xs font-medium text-ink-2" title={f.source_video}>{f.source_video}</div>}
                  <button type="button" aria-pressed={selectedId === f.id} onClick={()=>setSelectedId(f.id)} className={cn("block w-full border-b px-3 py-2 text-left", selectedId===f.id ? "bg-accent-soft" : "hover:bg-hover")}>
                    <span className="flex items-center gap-2">
                      {status === "" && <StatusIcon status={f.review_status} />}
                      <span className="tabular-nums">Frame {Number(f.frame_number).toLocaleString()}</span>
                      {f.capture_trigger !== "ai_standard" && <span className="ml-auto truncate text-xs text-ink-3">{ORIGIN[f.capture_trigger] ?? f.capture_trigger}</span>}
                    </span>
                    {users && person && <span className="block truncate text-xs text-ink-3">{person}</span>}
                  </button>
                </Fragment>
              );
            })}
            {filtered.length===0 && <p className="p-3 text-ink-3">{status === "pending_review" && !q ? "Nothing left to review here." : "No frames found."}</p>}
          </div>
          <p className="border-t px-3 py-2 text-xs tabular-nums text-ink-3">{frames.length >= PAGE ? `The first ${PAGE} frames` : `${filtered.length} ${filtered.length === 1 ? "frame" : "frames"}`}</p>
        </Card>

        <Card className="order-first overflow-hidden lg:order-none">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2.5">
            <div className="flex gap-1">
              <Button variant="outline" size="icon" aria-label="Previous frame" title="Previous frame (\u2190)" onClick={()=>go(-1)} disabled={currentIndex <= 0}><ChevronLeft /></Button>
              <Button variant="outline" size="icon" aria-label="Next frame" title="Next frame (\u2192)" onClick={()=>go(1)} disabled={currentIndex < 0 || currentIndex >= filtered.length - 1}><ChevronRight /></Button>
            </div>
            <div className="order-first w-full min-w-0 sm:order-none sm:w-auto sm:flex-1">
              <h2 className="flex items-center gap-2 font-semibold tabular-nums">{frame ? `Frame ${Number(frame.frame_number).toLocaleString()}` : "No frame selected"}{frame && frame.review_status !== "pending_review" && <Badge tone={frame.review_status === "accepted" ? "green" : "red"}>{frame.review_status === "accepted" ? <Check /> : <X />}{frame.review_status === "accepted" ? "Accepted" : "Rejected"}</Badge>}</h2>
              <p className="truncate text-xs text-ink-3">{frame ? `${currentIndex >= 0 ? `${currentIndex + 1} of ${filtered.length}, ` : ""}${frame.source_video}` : filtered.length ? "Choose one from the list." : "The list is empty."}</p>
            </div>
            <div className="flex flex-1 gap-2 sm:flex-none [&>*]:flex-1">
              <Button variant="danger" title="Reject (R)" onClick={()=>void review("rejected")} disabled={!frame || saving}><X />Reject</Button>
              <Button variant="success" title="Accept (A)" onClick={()=>void review("accepted")} disabled={!frame || saving}><Check />Accept</Button>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 border-t bg-inset px-3 py-2">
            <Segmented small label="Tool" value={mode} options={TOOLS} onChange={setMode} />
            <label className="flex items-center gap-2 text-[13px] text-ink-2">New boxes<Select className="w-44" value={newClass} onChange={e=>setNewClass(e.target.value)}>{classes.map(c=><option key={c} value={c}>{c}</option>)}</Select></label>
            <Button variant="ghost" onClick={addEmptyBox} disabled={!frame} title="Adds a box in the middle of the picture"><Plus />Add box</Button>
            <Button variant="ghost" onClick={deleteBox} disabled={activeIdx<0} title="Delete the selected box (Del)"><Trash2 />Delete box</Button>
            <Button variant="outline" className="ml-auto" onClick={()=>void saveAnnotations()} disabled={!frame || saving} title="Accept and Reject save the boxes too">Save labels</Button>
          </div>
          <div className="flex min-h-40 justify-center bg-black sm:min-h-60">
            {!frame && !filtered.length && <p className="self-center px-6 text-center text-white/60">{q || status !== "pending_review" || moreFilters ? "No frame matches the filters." : "New frames appear here after an extraction."}</p>}
            {frame && (
              <div className="relative h-fit w-fit max-w-full">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img ref={imgRef} src={frameImageUrl(frame.id)} alt={`Frame ${frame.frame_number} of ${frame.source_video}`} className="max-h-[calc(100dvh-var(--above)-11.65rem)] min-h-40 w-auto select-none" onLoad={()=>setDets(d=>[...d])} />
                <canvas ref={canvasRef} className={cn("absolute left-0 top-0", mode === "draw" ? "cursor-crosshair" : "cursor-pointer")} onMouseDown={onMouseDown} onMouseMove={onMouseMove} onMouseUp={onMouseUp} onMouseLeave={onMouseUp} />
              </div>
            )}
          </div>
          <div className="flex min-h-[52px] flex-wrap items-center gap-x-3 gap-y-1 border-t px-3 py-2 text-[13px]">
            {activeIdx >= 0 && dets[activeIdx] ? <>
              <label className="flex items-center gap-2 text-ink-2">Selected box<Select className="w-52" value={dets[activeIdx].class_name || ""} onChange={e=>updateActiveClass(e.target.value)}>{!classes.includes(dets[activeIdx].class_name) && <option value={dets[activeIdx].class_name}>{dets[activeIdx].class_name || "Choose a class"}</option>}{classes.map(c=><option key={c} value={c}>{c}</option>)}</Select></label>
              <span className="tabular-nums text-ink-3" title="Left, top, right, bottom in pixels">{dets[activeIdx].xyxy.map(n=>Math.round(n)).join(", ")}</span>
            </> : <span className="text-ink-3">{!frame ? "" : mode === "draw" ? "Drag over a vehicle to draw a box around it." : !dets.length ? "No boxes. Choose Draw to add one." : `${dets.length} ${dets.length === 1 ? "box" : "boxes"}. Click one to change its class, drag it to move it.`}</span>}
            <Shortcuts keys={SHORTCUTS} className="ml-auto" panelClass="bottom-full right-0 mb-2" />
          </div>
        </Card>
      </div>
    </div>
  );
}

function StatusIcon({ status }: { status: string }) {
  const [Icon, color, label] = status === "accepted" ? [CircleCheck, "text-good-text", "Accepted"] as const : status === "rejected" ? [CircleX, "text-bad-text", "Rejected"] as const : [CircleDashed, "text-ink-3", "Pending"] as const;
  return <Icon aria-label={label} className={cn("h-4 w-4 shrink-0", color)} />;
}

function clamp(v:number,min:number,max:number){ return Math.max(min, Math.min(max, v)); }
