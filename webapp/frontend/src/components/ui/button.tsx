import * as React from "react";
import { cn } from "@/lib/utils";

const VARIANTS = {
  default: "border-transparent bg-accent text-white hover:bg-accent-hover",
  success: "border-transparent bg-good text-white hover:bg-good-hover",
  outline: "border-line-strong bg-panel text-ink hover:bg-hover",
  ghost: "border-transparent text-ink-2 hover:bg-hover hover:text-ink",
  danger: "border-line-strong bg-panel text-bad-text hover:border-bad hover:bg-bad hover:text-white",
};
const SIZES = { md: "h-9 px-3.5 text-sm", sm: "h-8 px-2.5 text-[13px]", icon: "h-9 w-9", "icon-sm": "h-8 w-8" };
type Look = { variant?: keyof typeof VARIANTS; size?: keyof typeof SIZES };

/** The look of a button, for links and file labels. */
export const buttonClass = ({ variant = "default", size = "md" }: Look = {}, className?: string) =>
  cn("inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md border font-medium transition-colors disabled:pointer-events-none disabled:opacity-45 [&>svg]:h-4 [&>svg]:w-4 [&>svg]:shrink-0", VARIANTS[variant], SIZES[size], className);

export function Button({ className, variant, size, type = "button", ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & Look) {
  return <button type={type} className={buttonClass({ variant, size }, className)} {...props} />;
}

/** Buttons of one kind, joined into one control. */
export function ButtonGroup({ label, children }: { label: string; children: React.ReactNode }) {
  return <div role="group" aria-label={label} className="flex [&>*+*]:-ml-px [&>*:first-child]:rounded-l-md [&>*:last-child]:rounded-r-md [&>*]:rounded-none [&>*]:focus-visible:z-10">{children}</div>;
}

/** A button that opens the file chooser. */
export function FileButton({ accept, onFile, disabled, children, variant = "outline", size }: Look & { accept: string; onFile: (file: File) => void; disabled?: boolean; children: React.ReactNode }) {
  return (
    <label className={buttonClass({ variant, size }, cn("cursor-pointer has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent-text", disabled && "pointer-events-none opacity-45"))}>
      {children}
      <input type="file" accept={accept} className="sr-only" disabled={disabled} onChange={(e) => { const file = e.target.files?.[0]; if (file) onFile(file); e.currentTarget.value = ""; }} />
    </label>
  );
}
