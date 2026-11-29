import clsx from 'clsx';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { forwardRef } from 'react';

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger';

export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant; size?: 'sm' | 'md'; icon?: ReactNode;
}>(function Button({ variant = 'secondary', size = 'md', icon, className, children, ...rest }, ref) {
  return (
    <button
      ref={ref}
      className={clsx(
        'inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition-colors whitespace-nowrap',
        'disabled:opacity-45 disabled:pointer-events-none',
        size === 'sm' ? 'h-6 px-2 text-[12px]' : 'h-7 px-3 text-[12.5px]',
        variant === 'primary' && 'bg-accent text-on-accent hover:bg-accent-2',
        variant === 'secondary' && 'bg-bg-3 text-fg border border-line-2 hover:bg-bg-4',
        variant === 'ghost' && 'text-fg-2 hover:text-fg hover:bg-bg-3',
        variant === 'danger' && 'text-red border border-line-2 hover:bg-red-soft',
        className,
      )}
      {...rest}
    >
      {icon}
      {children}
    </button>
  );
});

export function IconButton({ label, active, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string; active?: boolean;
}) {
  return (
    <button
      title={label}
      aria-label={label}
      className={clsx(
        'inline-flex h-6 w-6 items-center justify-center rounded-md text-fg-3 transition-colors hover:bg-bg-3 hover:text-fg',
        active && 'bg-bg-3 text-fg',
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}

export function Badge({ tone = 'muted', children, className }: { tone?: 'muted' | 'accent' | 'red' | 'green' | 'amber' | 'blue'; children: ReactNode; className?: string }) {
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-1 rounded px-1.5 text-[10.5px] font-medium leading-[18px] whitespace-nowrap',
        tone === 'muted' && 'bg-bg-3 text-fg-2',
        tone === 'accent' && 'bg-accent-soft text-accent',
        tone === 'red' && 'bg-red-soft text-red',
        tone === 'green' && 'bg-green-soft text-green',
        tone === 'amber' && 'bg-amber-soft text-amber',
        tone === 'blue' && 'bg-blue-soft text-blue',
        className,
      )}
    >
      {children}
    </span>
  );
}

export function Kbd({ keys }: { keys: string }) {
  return <kbd>{keys}</kbd>;
}

export function Spinner({ size = 12 }: { size?: number }) {
  return (
    <svg className="spin" width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label?: string }) {
  return (
    <button
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={clsx('relative h-[18px] w-8 shrink-0 rounded-full transition-colors', checked ? 'bg-accent' : 'bg-bg-4 border border-line-2')}
    >
      <span className={clsx('absolute top-1/2 h-3 w-3 -translate-y-1/2 rounded-full bg-white shadow transition-all', checked ? 'left-[16px]' : 'left-[3px]')} />
    </button>
  );
}

export function SectionLabel({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex h-[30px] items-center justify-between px-3 text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-3">
      <span>{children}</span>
      {right}
    </div>
  );
}

export function SeverityIcon({ severity, size = 14 }: { severity: 'high' | 'medium' | 'low'; size?: number }) {
  const color = severity === 'high' ? 'var(--red)' : severity === 'medium' ? 'var(--amber)' : 'var(--blue)';
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" className="shrink-0">
      {severity === 'high' && (<><circle cx="12" cy="12" r="9.5" /><path d="m15 9-6 6M9 9l6 6" /></>)}
      {severity === 'medium' && (<><path d="m21.7 18-8-14a2 2 0 0 0-3.4 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3" /><path d="M12 9v4M12 17h.01" /></>)}
      {severity === 'low' && (<><circle cx="12" cy="12" r="9.5" /><path d="M12 16v-4M12 8h.01" /></>)}
    </svg>
  );
}
