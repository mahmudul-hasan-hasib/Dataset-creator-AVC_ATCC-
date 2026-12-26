/** The mark of the app: a capture frame around a lane marking. Same drawing as app/icon.svg. */
export function BrandMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden className={className}>
      <rect width="32" height="32" rx="7" className="fill-accent" />
      <path d="M7 12V9a2 2 0 0 1 2-2h3M20 7h3a2 2 0 0 1 2 2v3M25 20v3a2 2 0 0 1-2 2h-3M12 25H9a2 2 0 0 1-2-2v-3" fill="none" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M16 11v3M16 18v3" className="stroke-warn" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}
export const Brand = () => <span className="flex items-center gap-2.5 whitespace-nowrap font-display text-base font-semibold leading-none"><BrandMark className="h-7 w-7" />Frame Extractor</span>;
