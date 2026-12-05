import clsx from 'clsx';
import { CircleAlert, CircleCheck, Cpu, Info, TriangleAlert, X } from 'lucide-react';
import type { ModelLoad, ModelLoadDone } from '../lib/types';
import { gpuShare, keepIdleModels, unloadIdleModels, useStore } from '../store';
import { Button, Spinner } from './ui';

const gb = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`;

/** A local model loading into memory: what it is doing, how far it is, how long it has taken. */
function LoadingCard({ load }: { load: ModelLoad }) {
  const measured = load.progress != null && load.sizeBytes != null;
  const reading = measured && load.progress! >= 0.01;
  let detail: string;
  if (reading) detail = `Reading the model into memory: ${gb(load.progress! * load.sizeBytes!)} of ${gb(load.sizeBytes!)}`;
  else if (measured) detail = 'Starting the model runner and checking the GPU…';
  else detail = load.sizeBytes ? `Loading ${gb(load.sizeBytes)} into memory…` : 'Loading into memory…';
  return (
    <div className="glass rise pointer-events-auto rounded-lg border border-line-2 px-3 py-2.5 text-[12.5px]" data-model-loading={load.model}>
      <div className="flex items-center gap-2 font-medium">
        <Spinner size={13} />
        <span className="min-w-0 flex-1 truncate">Loading {load.model}</span>
        <span className="font-normal tabular-nums text-fg-3">{reading ? `${Math.round(load.progress! * 100)}% · ` : ''}{Math.round(load.seconds)} s</span>
      </div>
      <div className="mt-2 h-1 overflow-hidden rounded-full bg-bg-3">
        {reading
          ? <div className="h-full rounded-full bg-accent transition-all duration-500" style={{ width: `${load.progress! * 100}%` }} />
          : <div className="progress-indeterminate h-full" />}
      </div>
      <p className="mt-1.5 text-fg-2">{detail}</p>
    </div>
  );
}

function LoadedCard({ done }: { done: ModelLoadDone }) {
  return (
    <div className="glass rise pointer-events-auto flex items-start gap-2.5 rounded-lg border border-line-2 px-3 py-2.5 text-[12.5px]">
      {done.ok
        ? <CircleCheck size={15} className="mt-px shrink-0 text-green" />
        : <CircleAlert size={15} className="mt-px shrink-0 text-red" />}
      <span className="min-w-0 flex-1">
        {done.ok ? (
          <>
            <span className="font-medium">{done.model} is loaded</span>
            <span className="text-fg-2"> in {done.seconds} s{done.sizeBytes ? ` · ${gb(done.sizeBytes)}` : ''}
              {done.gpuPercent != null ? ` · ${gpuShare(done.gpuPercent)}` : ''}</span>
          </>
        ) : (
          <>
            <span className="font-medium">Couldn't load {done.model}</span>
            <span className="block text-fg-2">{done.error}</span>
          </>
        )}
      </span>
    </div>
  );
}

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  const idle = useStore((s) => s.idleModels);
  const { loading, last } = useStore((s) => s.modelLoad);
  return (
    <div className="pointer-events-none fixed bottom-8 right-3 z-[80] flex w-[340px] flex-col gap-2">
      {loading.map((l) => <LoadingCard key={`${l.provider}|${l.model}`} load={l} />)}
      {loading.length === 0 && last && <LoadedCard done={last} />}
      {idle.length > 0 && (
        <div className="glass rise pointer-events-auto rounded-lg border border-line-2 px-3 py-2.5 text-[12.5px]">
          <div className="flex items-center gap-2 font-medium">
            <Cpu size={15} className="shrink-0 text-amber" />
            {idle.length === 1 ? 'A local model is idle' : `${idle.length} local models are idle`}
          </div>
          <p className="mt-1 text-fg-2">
            {idle.map((m) => `${m.model} (unused for ${m.idleMinutes} min)`).join(', ')}{' '}
            {idle.length === 1 ? 'is' : 'are'} still loaded and using memory, but nothing is being debugged or asked.
          </p>
          <div className="mt-2 flex gap-1.5">
            <Button size="sm" variant="primary" onClick={() => void unloadIdleModels(idle.map((m) => m.id))}>Unload</Button>
            <Button size="sm" onClick={() => void keepIdleModels(idle.map((m) => m.id))}>Keep loaded</Button>
          </div>
        </div>
      )}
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
