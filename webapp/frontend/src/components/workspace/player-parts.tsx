import { CircleAlert, CircleCheck, EyeOff, Info, LoaderCircle } from "lucide-react";
import type { ModelStatus, VideoMeta } from "@/components/app-context";
import type { PlayerStats, PreviewState } from "@/components/video-player";
import { Badge } from "@/components/ui/badge";
import { buttonClass } from "@/components/ui/button";
import { Row } from "@/components/ui/page-header";
import { Popover } from "@/components/ui/popover";
import { useCurrentFrame } from "@/lib/frame-store";
import { formatTime } from "@/lib/playback";

export function Timeline({ total, fps, enabled, onSeek }: { total: number; fps: number; enabled: boolean; onSeek: (frame: number) => void }) {
  const frame = useCurrentFrame();
  const last = Math.max(0, total - 1);
  const at = Math.min(frame, last);
  return (
    <div>
      <input type="range" aria-label="Timeline" aria-valuetext={formatTime(at, fps)} min={0} max={last} value={at} onChange={(e) => onSeek(Number(e.target.value))} disabled={!enabled}
        className="timeline" style={{ "--at": last ? at / last : 0 } as React.CSSProperties} />
      <div className="flex justify-between gap-2 whitespace-nowrap text-xs tabular-nums text-ink-3 sm:text-[13px]">
        <span><span className="font-medium text-ink">{formatTime(frame, fps)}</span> / {formatTime(total, fps)}</span>
        <span>Frame <span className="font-medium text-ink">{frame.toLocaleString()}</span> / {last.toLocaleString()}</span>
      </div>
    </div>
  );
}

/** What the detector is doing right now, so a video without boxes is never a riddle. */
export function DetectionState({ status, on, offline }: { status: ModelStatus | null; on: boolean; offline: boolean }) {
  if (offline) return <Badge><CircleAlert aria-hidden />No connection</Badge>;
  if (!on) return <Badge><EyeOff aria-hidden />Boxes off</Badge>;
  if (status?.loaded) return <Badge tone="green"><CircleCheck aria-hidden />Detection on</Badge>;
  if (!status || status.loading) return <Badge tone="blue"><LoaderCircle aria-hidden className="animate-spin" />Detection starts when the model is ready</Badge>;
  return <Badge tone="red" title={status.error}><CircleAlert aria-hidden />Detection unavailable</Badge>;
}

export function PreviewBadge({ preview }: { preview: PreviewState | null }) {
  if (!preview || preview.status === "ready") return null;
  if (preview.status === "building" || preview.status === "queued") return <Badge tone="blue"><LoaderCircle aria-hidden className="animate-spin" />Preparing smooth playback {preview.progress.toFixed(0)}%</Badge>;
  if (preview.status === "failed" || preview.status === "unavailable") return <Badge tone="amber" title={preview.error}>Frame-by-frame preview</Badge>;
  return null;
}

/** Facts about the file, one click away. */
export function VideoDetails({ meta, path, speed, stats }: { meta: VideoMeta; path: string; speed: number; stats: PlayerStats | null }) {
  return (
    <Popover label="Video details" trigger={<Info />} triggerClass={buttonClass({ variant: "ghost", size: "icon" })} panelClass="left-0 top-full mt-1 w-80 p-4">
      <h2 className="mb-2 font-semibold">Video details</h2>
      <Row label="Picture" value={`${meta.width} × ${meta.height}`} />
      <Row label="Frame rate" value={`${meta.fps.toFixed(2)} fps`} />
      <Row label="Length" value={`${formatTime(meta.frame_count, meta.fps).slice(0, 8)}, ${meta.frame_count.toLocaleString()} frames`} />
      <Row label="Playback" value={<span data-testid="playback-rate">{stats ? `${speed}x, ${stats.sourceFps.toFixed(0)} fps of video, ${stats.drawnFps.toFixed(0)} shown` : `${speed}x`}</span>} />
      <Row label="File" value={path} wrap />
    </Popover>
  );
}
