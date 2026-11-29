/** Monochrome line mark in the Rhine manner: ink strokes, no fill, inherits currentColor. */
export function BrandMark({ className = "h-9 w-9 text-ink" }: { className?: string }) {
  return (
    <svg className={`${className} shrink-0`} viewBox="0 0 32 32" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path d="M3 3h6M3 3v6M29 3h-6M29 3v6M3 29h6M3 29v-6M29 29h-6M29 29v-6" strokeWidth="1.2" />
      <path d="M9 11h12M9 16h7" strokeLinecap="square" />
      <path d="m15.5 21.5 3 3 6-7" strokeLinecap="square" />
    </svg>
  );
}
