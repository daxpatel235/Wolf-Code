import { useId } from 'react';

// The "wild W": a fanged W torn by three claw marks. Same geometry as packaging/icons/wolfcode.svg
// (both come from scripts/make_icons.py; re-run it and copy the printed path data if the design changes).
export const LOGO_W = 'M67.9 128 L140.1 128 L188 262.2 L256 114.9 L324 262.2 L371.9 128 L444.1 128 L332 441.8 L256 277.1 L180 441.8 Z';
export const LOGO_CLAWS = [
  'M268 330 L305.4 273.5 L338.4 197.6 L294 267.3 Z',
  'M300 330 L337.4 273.5 L370.4 197.6 L326 267.3 Z',
  'M332 330 L369.4 273.5 L402.4 197.6 L358 267.3 Z',
];

/** The Wolf Code mark as vector art, so it stays sharp at any size and screen scaling. */
export function Logo({ size = 24, className }: { size?: number; className?: string }) {
  const id = useId().replace(/:/g, '');
  return (
    <svg width={size} height={size} viewBox="0 0 512 512" className={className} aria-label="Wolf Code" role="img">
      <defs>
        <linearGradient id={`bg${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#4f46e5" />
          <stop offset="1" stopColor="#9333ea" />
        </linearGradient>
        <mask id={`claws${id}`} maskUnits="userSpaceOnUse" x="0" y="0" width="512" height="512">
          <rect width="512" height="512" fill="#fff" />
          {LOGO_CLAWS.map((d) => <path key={d} d={d} fill="#000" />)}
        </mask>
      </defs>
      <rect x="16" y="16" width="480" height="480" rx="112" fill={`url(#bg${id})`} />
      <path d={LOGO_W} fill="#fff" mask={`url(#claws${id})`} />
    </svg>
  );
}
