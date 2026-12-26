export const SPEEDS = [0.25, 0.5, 1, 1.5, 2, 4] as const;

/** Preview copies show frame N at N / fps; aim for the middle of the frame when seeking. */
export const frameToTime = (frame: number, fps: number) => (frame + 0.5) / fps;
export const timeToFrame = (mediaTime: number, fps: number) => Math.round(mediaTime * fps);
export const clampFrame = (frame: number, total: number) => Math.max(0, Math.min(Math.max(0, total - 1), Math.round(frame)));

export function formatTime(frame: number, fps: number) {
  const ms = Math.round((frame / Math.max(1, fps)) * 1000);
  const pad = (n: number, w = 2) => String(n).padStart(w, "0");
  return `${pad(Math.floor(ms / 3600000))}:${pad(Math.floor(ms / 60000) % 60)}:${pad(Math.floor(ms / 1000) % 60)}.${pad(ms % 1000, 3)}`;
}
