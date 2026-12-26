import { useSyncExternalStore } from "react";

/**
 * The frame on screen. It changes up to 15 times a second while playing, so it lives outside
 * React state: only components that call useCurrentFrame render again, not the whole page.
 */
let current = 0;
const listeners = new Set<() => void>();

export const getCurrentFrame = () => current;
export function setCurrentFrame(frame: number) {
  if (frame === current) return;
  current = frame;
  listeners.forEach((notify) => notify());
}
const subscribe = (notify: () => void) => { listeners.add(notify); return () => { listeners.delete(notify); }; };
export const useCurrentFrame = () => useSyncExternalStore(subscribe, getCurrentFrame, () => 0);
