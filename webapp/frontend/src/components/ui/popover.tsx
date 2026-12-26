"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";

/** A button that opens a small panel. It closes on Escape or on a click elsewhere. */
export function Popover({ label, trigger, triggerClass, panelClass, className, children }: { label: string; trigger: React.ReactNode; triggerClass: string; panelClass?: string; className?: string; children: React.ReactNode | ((close: () => void) => React.ReactNode) }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const stayInside = () => {
      if (!panel.current) return;
      panel.current.style.translate = "";
      const { left, right } = panel.current.getBoundingClientRect();
      const edge = document.documentElement.clientWidth - 8;
      panel.current.style.translate = `${Math.max(Math.min(0, edge - right), 8 - left)}px`;
    };
    stayInside();
    const later = () => requestAnimationFrame(stayInside); // once the page around it has its new size
    window.addEventListener("resize", later);
    return () => window.removeEventListener("resize", later);
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); root.current?.querySelector("button")?.focus(); } };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);
  return (
    <div ref={root} className={cn("relative", className)}>
      <button type="button" aria-label={label} title={label} aria-expanded={open} onClick={() => setOpen((v) => !v)} className={triggerClass}>{trigger}</button>
      {open && <div ref={panel} className={cn("absolute z-30 rounded-lg border bg-panel shadow-pop", panelClass)}>{typeof children === "function" ? children(() => setOpen(false)) : children}</div>}
    </div>
  );
}
