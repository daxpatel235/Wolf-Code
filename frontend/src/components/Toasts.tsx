import clsx from 'clsx';
import { CircleAlert, CircleCheck, Info, TriangleAlert, X } from 'lucide-react';
import { useStore } from '../store';

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return (
    <div className="pointer-events-none fixed bottom-8 right-3 z-[80] flex w-[340px] flex-col gap-2">
      {toasts.map((t) => {
        const Icon = { success: CircleCheck, error: CircleAlert, warning: TriangleAlert, info: Info }[t.kind];
        return (
          <div key={t.id} className="glass rise pointer-events-auto flex items-start gap-2.5 rounded-lg border border-line-2 px-3 py-2.5 text-[12.5px]">
            <Icon size={15} className={clsx('mt-px shrink-0', { success: 'text-green', error: 'text-red', warning: 'text-amber', info: 'text-blue' }[t.kind])} />
            <span className="flex-1">{t.text}</span>
            <button className="text-fg-3 hover:text-fg" onClick={() => useStore.setState((s) => ({ toasts: s.toasts.filter((x) => x.id !== t.id) }))}>
              <X size={13} />
            </button>
          </div>
        );
      })}
    </div>
  );
}
