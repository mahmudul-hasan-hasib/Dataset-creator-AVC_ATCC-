"use client";
import { useEffect, useState } from "react";
import { Input } from "@/components/ui/input";

/** Saves when the field is left or Enter is pressed. Emptying it restores the default folder. */
export function FolderField({ label, value, onSave }: { label: string; value: string; onSave: (path: string) => Promise<void> }) {
  const [text, setText] = useState(value);
  const [error, setError] = useState("");
  useEffect(() => { setText(value); setError(""); }, [value]);
  const save = async () => {
    if (text.trim() === value) { setText(value); setError(""); return; }
    try { await onSave(text); setError(""); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <label className="block">
      <span className="mb-1.5 block text-[13px] font-medium text-ink-2">{label}</span>
      <Input value={text} title={text} onChange={(e) => setText(e.target.value)} onBlur={() => void save()} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} aria-invalid={!!error} />
      {error && <span role="alert" className="mt-1 block text-xs text-bad-text">{error} Still using {value}</span>}
    </label>
  );
}
