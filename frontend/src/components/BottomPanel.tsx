import { useEffect, useRef } from 'react';
import clsx from 'clsx';
import { ChevronDown, File, Trash2, X } from 'lucide-react';
import { openFile, toggle, useStore } from '../store';
import { basename, dirname, fileColor, relPath } from '../lib/util';
import { IconButton, SeverityIcon } from './ui';

export function BottomPanel() {
  const tab = useStore((s) => s.panelTab);
  const analyses = useStore((s) => s.analyses);
  const count = Object.values(analyses).reduce((n, a) => n + (a.status === 'done' ? a.result?.errors.length ?? 0 : 0), 0);
  const tabBtn = (key: 'problems' | 'output', label: string, badge?: number) => (
    <button
      onClick={() => toggle.panelTab(key)}
      className={clsx('relative flex h-full items-center gap-1.5 px-1 text-[11px] font-medium uppercase tracking-[0.06em]', tab === key ? 'text-fg' : 'text-fg-3 hover:text-fg-2')}
    >
      {label}
      {!!badge && <span className="rounded-full bg-bg-4 px-1.5 text-[10px] leading-4 text-fg-2">{badge}</span>}
      {tab === key && <span className="absolute inset-x-0 bottom-0 h-px bg-accent" />}
    </button>
  );
  return (
    <div className="flex h-full flex-col border-t border-line bg-bg-2">
      <div className="flex h-[32px] shrink-0 items-stretch gap-4 px-3">
        {tabBtn('problems', 'Problems', count)}
        {tabBtn('output', 'Output')}
        <div className="flex-1" />
        <div className="flex items-center gap-0.5">
          {tab === 'output' && <IconButton label="Clear output" onClick={() => useStore.setState({ log: [] })}><Trash2 size={13} /></IconButton>}
          {tab === 'problems' && <SeverityFilter />}
          <IconButton label="Hide panel" onClick={toggle.panel}><X size={14} /></IconButton>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">{tab === 'problems' ? <Problems /> : <Output />}</div>
    </div>
  );
}

function SeverityFilter() {
  const f = useStore((s) => s.severityFilter);
  return (
    <div className="mr-1 flex items-center rounded-md border border-line-2 p-0.5">
      {(['all', 'high', 'medium', 'low'] as const).map((k) => (
        <button key={k} onClick={() => useStore.setState({ severityFilter: k })}
          className={clsx('rounded px-1.5 text-[11px] capitalize leading-[18px]', f === k ? 'bg-bg-4 text-fg' : 'text-fg-3 hover:text-fg-2')}>
          {k}
        </button>
      ))}
    </div>
  );
}

function Problems() {
  const analyses = useStore((s) => s.analyses);
  const filter = useStore((s) => s.severityFilter);
  const root = useStore((s) => s.workspace?.root);
  const files = Object.values(analyses).filter((a) => a.status === 'done' && a.result?.errors.length);
  if (!files.length) {
    const ran = Object.values(analyses).some((a) => a.status !== 'running');
    return <div className="px-4 py-3 text-[12.5px] text-fg-3">{ran ? 'No problems found.' : 'No problems yet. Debug a file to see what the agent finds.'}</div>;
  }
  return (
    <div className="py-1">
      {files.map((a) => {
        const issues = a.result!.errors.filter((e) => filter === 'all' || e.severity === filter);
        if (!issues.length) return null;
        return (
          <div key={a.path}>
            <div className="flex h-[22px] items-center gap-1.5 px-2 text-[12.5px]">
              <ChevronDown size={13} className="text-fg-3" />
              <File size={13} style={{ color: fileColor(a.path) }} />
              <span className="font-medium">{basename(a.path)}</span>
              <span className="truncate text-[11.5px] text-fg-3">{dirname(relPath(a.path, root)) === relPath(a.path, root) ? '' : dirname(relPath(a.path, root))}</span>
              <span className="rounded-full bg-bg-4 px-1.5 text-[10px] leading-4 text-fg-2">{issues.length}</span>
            </div>
            {issues.map((e, i) => (
              <button key={i} onClick={() => openFile(a.path, e.line)}
                className="flex min-h-[22px] w-full items-start gap-2 py-[3px] pl-[34px] pr-3 text-left text-[12.5px] hover:bg-bg-3">
                <span className="mt-[2px]"><SeverityIcon severity={e.severity} size={13} /></span>
                <span className="min-w-0 flex-1 selectable">
                  {e.description} <span className="text-fg-3">· {e.type}</span>
                  {e.fix && <span className="block text-[11.5px] text-fg-3">Fix: {e.fix}</span>}
                </span>
                <span className="shrink-0 text-[11.5px] text-fg-3">[Ln {e.line || '?'}]</span>
              </button>
            ))}
          </div>
        );
      })}
    </div>
  );
}

function Output() {
  const log = useStore((s) => s.log);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => end.current?.scrollIntoView({ block: 'end' }), [log.length]);
  return (
    <div className="selectable px-3 py-1.5 font-mono text-[12px] leading-[19px]">
      {log.map((l, i) => (
        <div key={i} className={clsx(l.level === 'error' ? 'text-red' : l.level === 'warning' ? 'text-amber' : l.level === 'success' ? 'text-fg' : 'text-fg-2')}>
          <span className="text-fg-3">{l.time}</span>  {l.text}
        </div>
      ))}
      <div ref={end} />
    </div>
  );
}
