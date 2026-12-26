"use client";
import { useEffect, useRef } from "react";

/** A modal window. Escape closes it; a click outside does not, so typed text is never lost. */
export function Dialog({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (open && !dialog?.open) dialog?.showModal();
    if (!open && dialog?.open) dialog.close();
  }, [open]);
  return (
    <dialog ref={ref} aria-label={title} onClose={onClose} className="!m-auto w-[calc(100vw-2rem)] max-w-md rounded-lg border bg-panel p-0 text-ink shadow-pop backdrop:bg-black/50">
      {open && <div className="p-5"><h2 className="mb-4 font-display text-lg font-semibold">{title}</h2>{children}</div>}
    </dialog>
  );
}
