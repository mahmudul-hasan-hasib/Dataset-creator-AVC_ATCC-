"use client";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { api, checkHealth, frameUrl, isAbort, videoStreamUrl } from "@/lib/api";
import { usePoll } from "@/lib/use-poll";
import { placeLabel } from "@/lib/box-labels";
import { BoxTracks, type Detection } from "@/lib/box-tracks";
import { clampFrame, frameToTime, timeToFrame } from "@/lib/playback";

export type PlayerHandle = { seek: (frame: number) => void };
export type PlayerStats = { sourceFps: number; drawnFps: number };
export type PreviewState = {
  status: "checking" | "queued" | "building" | "ready" | "failed" | "missing" | "unavailable";
  progress: number;
  error?: string;
  stream_path?: string;
};
type BoxResult = { frame_index: number; width: number; height: number; detections: Detection[] };

type Props = {
  path: string;
  fps: number;
  total: number;
  initialFrame: number;
  playing: boolean;
  speed: number;
  boxes: { enabled: boolean; confidence: number; classes: string[] };
  onFrame: (frame: number) => void;
  onPlayingChange: (playing: boolean) => void;
  onStats: (stats: PlayerStats | null) => void;
  onPreview: (preview: PreviewState) => void;
  onDetectorDown: () => void;
};

const REPORT_MS = 66; // cap React updates while playing
const PREVIEW_WIDTH = 1280;
const JUMP_SECONDS = 2; // a longer seek shows another scene, so old boxes are dropped
const DETECTOR_SILENT_MS = 5000; // while playing, boxes this old would be misleading
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Video preview. Remount it (key={path}) for a new video.
 *
 * "video" mode: an HTML <video> of the browser-playable copy; speed is playbackRate.
 * "frames" mode: JPEGs drawn on a canvas by a clock, used until the copy is ready.
 */
export const VideoPlayer = forwardRef<PlayerHandle, Props>(function VideoPlayer(props, ref) {
  const { path, fps, total, playing, speed, boxes } = props;
  const latest = useRef(props);
  latest.current = props;

  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const overlayRef = useRef<HTMLCanvasElement>(null);
  const frameRef = useRef(clampFrame(props.initialFrame, total));
  const lastReport = useRef(0);
  const counters = useRef({ drawn: 0, first: -1, last: -1, since: 0, lastAt: 0 });
  const seekPlayback = useRef<((frame: number) => void) | null>(null); // set while "frames" mode plays
  const wanted = useRef<number | null>(null);
  const fetching = useRef(false);
  const unmount = useRef<AbortController | null>(null);
  const mounted = useRef(true);

  const [preview, setPreview] = useState<PreviewState>({ status: "checking", progress: 0 });
  const [videoFailed, setVideoFailed] = useState(false);
  const [encode, setEncode] = useState(false); // the browser could not play the usual copy
  const [error, setError] = useState("");
  const videoMode = preview.status === "ready" && !!preview.stream_path && !videoFailed;
  const videoModeRef = useRef(videoMode);
  videoModeRef.current = videoMode;

  useEffect(() => {
    mounted.current = true;
    unmount.current = new AbortController();
    return () => { mounted.current = false; unmount.current?.abort(); };
  }, []);

  /** Record that a frame is on screen. */
  const shown = useCallback((frame: number) => {
    const c = counters.current;
    if (frame !== frameRef.current || c.first < 0) c.drawn += 1;
    if (c.first < 0) { c.first = frame; c.since = performance.now(); c.drawn = 0; }
    c.last = frame;
    c.lastAt = performance.now();
    frameRef.current = frame;
    const now = performance.now();
    if (!latest.current.playing || now - lastReport.current >= REPORT_MS) {
      lastReport.current = now;
      latest.current.onFrame(frame);
    }
  }, []);

  // ---- preview copy ----------------------------------------------------
  const settled = ["ready", "failed", "unavailable"].includes(preview.status);
  usePoll(async (signal) => {
    const next = await api<PreviewState>("/api/video/preview", { method: "POST", body: JSON.stringify({ path, encode }), signal });
    if (signal.aborted) return;
    setPreview(next);
    latest.current.onPreview(next);
  }, { enabled: !settled, interval: 700, key: `${path}|${encode}` });

  /** A lost connection only needs a reload. A file the browser cannot decode needs another copy. */
  const onVideoError = async () => {
    const signal = unmount.current?.signal;
    const reachable = await checkHealth(signal).then((h) => h.ok, () => false);
    if (signal?.aborted) return;
    if (!reachable) await sleep(2000);
    else if (encode) { setVideoFailed(true); return; }
    else setEncode(true);
    if (!signal?.aborted) setPreview({ status: "checking", progress: 0 });
  };

  // ---- video mode ------------------------------------------------------
  const applyRate = useCallback(() => {
    const v = videoRef.current;
    if (!v) return;
    const rate = latest.current.speed;
    if (v.defaultPlaybackRate !== rate) v.defaultPlaybackRate = rate; // survives load()
    if (v.playbackRate !== rate) v.playbackRate = rate;
  }, []);

  useEffect(applyRate, [speed, videoMode, applyRate]);

  useEffect(() => {
    const v = videoRef.current;
    if (!videoMode || !v) return;
    let handle = 0;
    const onPresented: VideoFrameRequestCallback = (_now, meta) => {
      if (!v.seeking) shown(clampFrame(timeToFrame(meta.mediaTime, fps), total));
      handle = v.requestVideoFrameCallback(onPresented);
    };
    handle = v.requestVideoFrameCallback(onPresented);
    return () => v.cancelVideoFrameCallback(handle);
  }, [videoMode, fps, total, shown]);

  useEffect(() => {
    const v = videoRef.current;
    if (!videoMode || !v) return;
    if (!playing) {
      v.pause();
      v.currentTime = frameToTime(frameRef.current, fps); // show exactly the counted frame
      return;
    }
    if (v.ended) v.currentTime = 0;
    applyRate();
    v.play().catch((e: DOMException) => {
      if (e.name !== "AbortError") { setError(e.message); latest.current.onPlayingChange(false); }
    });
  }, [videoMode, playing, fps, applyRate]);

  // ---- frames mode -----------------------------------------------------
  const fetchFrame = useCallback(async (index: number, signal?: AbortSignal) => {
    const res = await fetch(frameUrl({ path, index, maxWidth: PREVIEW_WIDTH }), { cache: "no-store", signal });
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      throw new Error(body?.detail || `Preview failed (${res.status})`);
    }
    return createImageBitmap(await res.blob());
  }, [path]);

  const draw = useCallback((bitmap: ImageBitmap) => {
    const canvas = canvasRef.current;
    if (canvas) {
      if (canvas.width !== bitmap.width) canvas.width = bitmap.width;
      if (canvas.height !== bitmap.height) canvas.height = bitmap.height;
      canvas.getContext("2d")?.drawImage(bitmap, 0, 0);
    }
    bitmap.close();
  }, []);

  /** Show one still frame. While a request runs only the newest target is remembered. */
  const showStill = useCallback(async (frame: number) => {
    wanted.current = frame;
    if (fetching.current) return;
    fetching.current = true;
    try {
      while (wanted.current !== null && mounted.current && !videoModeRef.current) {
        const target = wanted.current;
        wanted.current = null;
        draw(await fetchFrame(target, unmount.current?.signal));
        setError("");
      }
    } catch (e) {
      if (mounted.current && !isAbort(e)) setError(e instanceof Error ? e.message : String(e));
    } finally {
      fetching.current = false;
    }
    // Asked for while the failed request was still under way (in development React mounts twice).
    if (mounted.current && !videoModeRef.current && wanted.current !== null) void showStill(wanted.current);
  }, [draw, fetchFrame]);

  useEffect(() => {
    if (!videoMode && !playing) void showStill(frameRef.current);
  }, [videoMode, playing, showStill]);

  useEffect(() => {
    if (videoMode || !playing) return;
    const abort = new AbortController();
    const end = total - 1;
    let queue: { frame: number; bitmap: ImageBitmap }[] = [];
    let position = frameRef.current >= end ? 0 : frameRef.current;
    let requested = position;
    let generation = 0;
    let latency = 0.05;
    let last = performance.now();
    let raf = 0;

    const clear = () => { queue.forEach((q) => q.bitmap.close()); queue = []; };
    seekPlayback.current = (frame) => { generation += 1; clear(); position = frame; requested = frame - 1; };

    // One request at a time. It asks for the frame that will be due when it arrives,
    // so a slow connection skips frames instead of falling behind.
    void (async () => {
      while (!abort.signal.aborted) {
        if (queue.length >= 4 || requested >= end) { await sleep(5); continue; }
        const mine = generation;
        const due = Math.floor(position + latency * latest.current.speed * fps);
        const target = Math.min(end, Math.max(requested + 1, due));
        requested = target;
        const started = performance.now();
        try {
          const bitmap = await fetchFrame(target, abort.signal);
          latency = latency * 0.8 + ((performance.now() - started) / 1000) * 0.2;
          if (abort.signal.aborted || mine !== generation) bitmap.close();
          else queue.push({ frame: target, bitmap });
        } catch (e) {
          if (abort.signal.aborted) return;
          setError(e instanceof Error ? e.message : String(e));
          latest.current.onPlayingChange(false);
          return;
        }
      }
    })();

    const tick = (now: number) => {
      position = Math.min(end, position + latest.current.speed * fps * Math.min(0.5, (now - last) / 1000));
      last = now;
      let due: { frame: number; bitmap: ImageBitmap } | undefined;
      while (queue.length && queue[0].frame <= position) {
        due?.bitmap.close();
        due = queue.shift();
      }
      if (due) { draw(due.bitmap); shown(due.frame); }
      if (position >= end && frameRef.current >= end) { latest.current.onPlayingChange(false); return; }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => { abort.abort(); cancelAnimationFrame(raf); clear(); seekPlayback.current = null; };
  }, [videoMode, playing, fps, total, draw, fetchFrame, shown]);

  // ---- seeking, stats --------------------------------------------------
  useImperativeHandle(ref, () => ({
    seek: (target: number) => {
      const frame = clampFrame(target, total);
      counters.current.first = -1;
      frameRef.current = frame;
      latest.current.onFrame(frame);
      const v = videoRef.current;
      if (videoModeRef.current && v) v.currentTime = frameToTime(frame, fps);
      else if (seekPlayback.current) seekPlayback.current(frame);
      else void showStill(frame);
    },
  }), [fps, total, showStill]);

  useEffect(() => {
    counters.current.first = -1;
    if (!playing) {
      latest.current.onFrame(frameRef.current); // flush the throttled counter
      latest.current.onStats(null);
      return;
    }
    const timer = setInterval(() => {
      const c = counters.current;
      const seconds = (c.lastAt - c.since) / 1000;
      if (c.first < 0 || seconds < 0.4) return;
      latest.current.onStats({ sourceFps: (c.last - c.first) / seconds, drawnFps: c.drawn / seconds });
      c.first = -1;
    }, 1000);
    return () => clearInterval(timer);
  }, [playing, speed, videoMode]);

  // ---- detection boxes -------------------------------------------------
  const classKey = boxes.classes.join("|");
  useEffect(() => {
    const canvas = overlayRef.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return;
    const wipe = () => context.clearRect(0, 0, canvas.width, canvas.height);
    wipe();
    if (!boxes.enabled || !boxes.classes.length) return;
    const abort = new AbortController();
    let raf = 0;
    let latency = 0.2;
    let retry = 1000;
    let pending: BoxResult[] = []; // detected ahead of playback, waiting for their frame
    const tracks = new BoxTracks(fps);
    let source = { width: 0, height: 0 };
    let answeredAt = performance.now();
    let drawnFrame = -1;
    let dirty = false;
    const resized = new ResizeObserver(() => { dirty = true; });
    resized.observe(canvas);

    void (async () => {
      let done = -1;
      while (!abort.signal.aborted) {
        const isPlaying = latest.current.playing;
        const ahead = isPlaying ? latency * latest.current.speed * fps : 0;
        const target = clampFrame(frameRef.current + ahead, total);
        if (target === done || document.hidden) { await sleep(60); continue; }
        const started = performance.now();
        try {
          const r = await api<BoxResult>("/api/video/detect", {
            method: "POST",
            body: JSON.stringify({ path, frame_index: target, confidence: boxes.confidence, selected_classes: boxes.classes }),
            signal: abort.signal,
          });
          latency = latency * 0.7 + ((performance.now() - started) / 1000) * 0.3;
          pending = [...pending.slice(-4), r]; // frame_index differs from the target inside a gap of the recording
          answeredAt = performance.now();
          done = target;
          retry = 1000;
        } catch {
          if (abort.signal.aborted) return;
          latest.current.onDetectorDown(); // the model may have to be loaded again
          await sleep(retry); // boxes are optional; never interrupt the preview
          retry = Math.min(8000, retry * 2);
        }
      }
    })();

    // The boxes live on their own canvas above the video, so the frame itself is never drawn on.
    const tick = () => {
      const now = frameRef.current;
      const isPlaying = latest.current.playing;
      const jump = JUMP_SECONDS * fps;
      if (drawnFrame >= 0 && Math.abs(now - drawnFrame) > jump) { tracks.clear(); dirty = true; }
      if (isPlaying && performance.now() - answeredAt > DETECTOR_SILENT_MS) { tracks.clear(); dirty = true; }
      pending = pending.filter((r) => {
        if (Math.abs(r.frame_index - now) > jump * Math.max(1, latest.current.speed)) return false;
        if (isPlaying && r.frame_index > now) return true;
        tracks.update(r.frame_index, r.detections, r);
        source = r;
        dirty = true;
        return false;
      });
      if (dirty || now !== drawnFrame) {
        drawBoxes(canvas, context, source, tracks.at(now, isPlaying));
        drawnFrame = now;
        dirty = false;
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => { abort.abort(); cancelAnimationFrame(raf); resized.disconnect(); wipe(); };
    // classKey stands in for boxes.classes, whose identity changes on every render
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, fps, total, boxes.enabled, boxes.confidence, classKey]);

  const layer = "absolute inset-0 h-full w-full object-contain";
  return (
    <div className="relative h-full w-full">
      {videoMode ? (
        <video
          ref={videoRef}
          src={videoStreamUrl(preview.stream_path as string)}
          className={layer}
          muted
          playsInline
          preload="auto"
          aria-label="Video preview"
          onLoadedMetadata={(e) => {
            applyRate();
            e.currentTarget.currentTime = frameToTime(frameRef.current, fps);
            if (latest.current.playing) void e.currentTarget.play().catch(() => undefined);
          }}
          onPlay={applyRate}
          onSeeked={applyRate}
          onEnded={() => latest.current.onPlayingChange(false)}
          onError={() => void onVideoError()}
        />
      ) : (
        <canvas ref={canvasRef} className={layer} aria-label="Video preview" role="img" />
      )}
      <canvas ref={overlayRef} className={`${layer} pointer-events-none`} aria-hidden />
      {error && <div role="alert" className="absolute inset-x-0 bottom-0 bg-red-900/80 px-3 py-2 text-center text-xs text-red-50">{error}</div>}
    </div>
  );
});

function drawBoxes(canvas: HTMLCanvasElement, context: CanvasRenderingContext2D, source: { width: number; height: number }, detections: Detection[]) {
  if (!source.width) return;
  const scale = Math.min(1, PREVIEW_WIDTH / source.width);
  canvas.width = Math.round(source.width * scale); // also clears the canvas
  canvas.height = Math.round(source.height * scale);
  // Canvas pixels per screen pixel: labels keep a readable size when the picture is small.
  const unit = canvas.clientWidth && canvas.clientHeight ? Math.min(2.5, Math.max(canvas.width / canvas.clientWidth, canvas.height / canvas.clientHeight)) : 1;
  context.font = `600 ${12 * unit}px system-ui, sans-serif`;
  context.lineWidth = 2 * unit;
  const labels: Parameters<typeof placeLabel>[0] = [];
  for (const d of detections) {
    const [x1, y1, x2, y2] = d.xyxy.map((v) => v * scale);
    const trackId = d.track_id ?? d.tracker_id;
    const label = `${trackId != null ? `#${trackId} ` : ''}${d.class_name} ${d.conf.toFixed(2)}`;
    const width = context.measureText(label).width + 8 * unit;
    const at = placeLabel(labels, { x: x1, y: y1 }, width, 18 * unit, canvas.width);
    context.strokeStyle = context.fillStyle = classColor(d.class_name);
    context.strokeRect(x1, y1, x2 - x1, y2 - y1);
    context.fillRect(at.x, at.y, width, 18 * unit);
    context.fillStyle = "#0b1020";
    context.fillText(label, at.x + 4 * unit, at.y + 13 * unit);
  }
}

function classColor(name: string) {
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return `hsl(${hash % 360} 85% 65%)`;
}
