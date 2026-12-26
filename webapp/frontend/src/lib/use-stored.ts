import { useState } from "react";

/** A layout choice that survives a reload, such as an open section. ``fallback`` counts until one is made. */
export function useStored(key: string, fallback: boolean) {
  const [chosen, setChosen] = useState<boolean | null>(() => {
    try { const saved = localStorage.getItem(key); return saved === null ? null : saved === "1"; } catch { return null; }
  });
  const choose = (next: boolean) => {
    setChosen(next);
    try { localStorage.setItem(key, next ? "1" : "0"); } catch { /* storage is blocked */ }
  };
  return [chosen ?? fallback, choose] as const;
}
