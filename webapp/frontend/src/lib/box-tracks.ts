export type Box = [number, number, number, number];
export type Detection = { class_name: string; conf: number; xyxy: Box; track_id?: number | null; tracker_id?: number | null };
type Track = Detection & { velocity: Box; frame: number; missed: number };

const HOLD_SECONDS = 1; // how long a vehicle the detector lost stays visible
const PREDICT_SECONDS = 0.5; // how far a box keeps moving without a new detection

function iou(a: Box, b: Box) {
  const w = Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
  const h = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
  if (w <= 0 || h <= 0) return 0;
  return (w * h) / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h);
}
const move = (box: Box, velocity: Box, frames: number) => box.map((v, i) => v + velocity[i] * frames) as Box;

function nms(detections: Detection[], threshold = 0.55): Detection[] {
  const order = detections.map((d, i) => ({ d, i })).sort((a, b) => b.d.conf - a.d.conf);
  const keep: Detection[] = [];
  for (const { d } of order) if (keep.every((k) => iou(d.xyxy, k.xyxy) < threshold)) keep.push(d);
  return keep;
}

function filterDetections(detections: Detection[], size?: { width: number; height: number }): Detection[] {
  const area = (b: Box) => Math.max(0, b[2] - b[0]) * Math.max(0, b[3] - b[1]);
  const inter = (a: Box, b: Box) => Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));
  let kept = detections;
  if (size?.width && size?.height) {
    const { width, height } = size;
    const frameArea = width * height;
    const edge = 0.01 * Math.min(width, height);
    kept = kept.filter(({ xyxy: [x1, y1, x2, y2] }) => {
      const a = area([x1, y1, x2, y2]);
      if (x2 - x1 < 0.03 * width || y2 - y1 < 0.03 * height || a < 0.0012 * frameArea) return false;
      return !(Math.min(x1, y1, width - x2, height - y2) <= edge && a < 0.02 * frameArea);
    });
  }
  const out: Detection[] = [];
  for (const d of nms(kept)) {
    const a = area(d.xyxy);
    if (out.some((k) => area(k.xyxy) >= a && inter(d.xyxy, k.xyxy) / Math.max(a, 1e-6) > 0.45)) continue;
    out.push(d);
  }
  return out;
}

/**
 * Keeps the latest detections on screen between detector results. Video frames arrive far
 * more often than detections, so each vehicle is carried along its last movement until the
 * next result, and one missed detection does not make it vanish.
 */
export class BoxTracks {
  private tracks: Track[] = [];
  private lastFrame = -1;
  private nextId = 1;
  constructor(private fps: number) {}

  clear() { this.tracks = []; this.lastFrame = -1; this.nextId = 1; }

  update(frame: number, detections: Detection[], size?: { width: number; height: number }) {
    detections = filterDetections(detections, size);
    const pairs: [number, Track, Detection][] = [];
    for (const track of this.tracks) for (const d of detections) {
      const overlap = Math.max(iou(this.predict(track, frame), d.xyxy), iou(track.xyxy, d.xyxy));
      if (overlap >= (track.class_name === d.class_name ? 0.2 : 0.5)) pairs.push([overlap, track, d]);
    }
    pairs.sort((a, b) => b[0] - a[0]);
    const matched = new Map<Detection, Track>();
    const used = new Set<Track>();
    for (const [, track, d] of pairs) if (!used.has(track) && !matched.has(d)) { used.add(track); matched.set(d, track); }
    const lost = this.tracks.filter((t) => !used.has(t) && t.missed < 1).map((t) => ({ ...t, missed: t.missed + 1 }));
    const seen = detections.map((d): Track => {
      const before = matched.get(d);
      const gap = before ? frame - before.frame : 0;
      const velocity = before ? (gap ? d.xyxy.map((v, i) => (v - before.xyxy[i]) / gap) as Box : before.velocity) : [0, 0, 0, 0] as Box;
      return { ...d, track_id: before?.track_id ?? this.nextId++, velocity, frame, missed: 0 };
    });
    this.tracks = [...lost, ...seen];
    this.lastFrame = frame;
  }

  /** Boxes to draw at `frame`. On a still frame that was itself detected, exactly its detections. */
  at(frame: number, playing: boolean): Detection[] {
    const exact = !playing && frame === this.lastFrame;
    return this.tracks
      .filter((t) => t.missed === 0 || (!exact && Math.abs(frame - t.frame) <= HOLD_SECONDS * this.fps))
      .map((t) => ({ class_name: t.class_name, conf: t.conf, xyxy: this.predict(t, frame), track_id: t.track_id }));
  }

  private predict(track: Track, frame: number) {
    const limit = PREDICT_SECONDS * this.fps;
    return move(track.xyxy, track.velocity, Math.max(-limit, Math.min(limit, frame - track.frame)));
  }
}
