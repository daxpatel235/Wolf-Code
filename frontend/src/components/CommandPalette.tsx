import { useEffect, useMemo, useRef, useState } from 'react';
import clsx from 'clsx';
import { Search } from 'lucide-react';
import {
  addFiles, addFolderToQueue, clearQueue, commitFixes, debugActive, debugWorkspace, exportReport, loadChangedFiles,
  newSession, openFile, openSetup, openWorkspace, refreshStatus, revertLast, setTheme, toggle, useModel, useStore,
} from '../store';
import { mod } from '../lib/util';

interface Cmd { id: string; label: string; group: string; keys?: string; run: () => unknown }

export function useCommands(): Cmd[] {
  const providers = useStore((s) => s.providers);
  const tree = useStore((s) => s.tree);
  const base: Cmd[] = [
    { id: 'debug', group: 'Agent', label: 'Debug active file (or queue)', keys: `${mod} ↵`, run: debugActive },
    { id: 'debugws', group: 'Agent', label: 'Debug every file in the folder', run: debugWorkspace },
    { id: 'focus', group: 'Agent', label: 'Ask the agent…', keys: `${mod} L`, run: () => { useStore.setState({ agentPanel: true }); setTimeout(() => document.getElementById('agent-input')?.focus(), 30); } },
    { id: 'new', group: 'Agent', label: 'New session', run: newSession },
    { id: 'open', group: 'File', label: 'Open folder…', keys: `${mod} O`, run: openWorkspace },
    { id: 'files', group: 'File', label: 'Add files to queue…', run: addFiles },
    { id: 'folder', group: 'File', label: "Add a folder's code files to queue…", run: addFolderToQueue },
    { id: 'clearq', group: 'File', label: 'Clear queue', run: clearQueue },
    { id: 'export', group: 'File', label: 'Export report (HTML)', run: exportReport },
    { id: 'changed', group: 'Git', label: 'Queue changed files only', run: loadChangedFiles },
    { id: 'commit', group: 'Git', label: 'Commit fixes to a new branch', run: commitFixes },
    { id: 'revert', group: 'Git', label: 'Revert last fix', run: revertLast },
    { id: 'settings', group: 'Settings', label: 'Open settings', keys: `${mod} ,`, run: () => toggle.settings('models') },
    { id: 'keys', group: 'Settings', label: 'Add or change an API key', run: () => toggle.settings('models') },
    { id: 'local', group: 'Settings', label: 'Local models and GPU', run: () => toggle.settings('local') },
    { id: 'setup', group: 'Settings', label: 'Set up local AI (install Ollama, download a model)', run: openSetup },
    { id: 'status', group: 'Settings', label: 'Check connection', run: refreshStatus },
    { id: 'dark', group: 'View', label: 'Theme: Dark', run: () => setTheme('dark') },
    { id: 'light', group: 'View', label: 'Theme: Light', run: () => setTheme('light') },
    { id: 'system', group: 'View', label: 'Theme: Match system', run: () => setTheme('system') },
    { id: 'sidebar', group: 'View', label: 'Toggle sidebar', keys: `${mod} B`, run: toggle.sidebar },
    { id: 'panel', group: 'View', label: 'Toggle bottom panel', keys: `${mod} J`, run: toggle.panel },
    { id: 'agent', group: 'View', label: 'Toggle agent panel', run: toggle.agent },
    { id: 'problems', group: 'View', label: 'Show problems', run: () => toggle.panelTab('problems') },
    { id: 'output', group: 'View', label: 'Show output', run: () => toggle.panelTab('output') },
  ];
  const models: Cmd[] = providers.filter((p) => p.configured).flatMap((p) =>
    Array.from(new Set([p.model, ...p.suggestedModels])).filter(Boolean).map((m) => ({
      id: `model:${p.id}:${m}`, group: 'Model', label: `Use ${m} · ${p.name}`, run: () => useModel(p.id, m),
    })));
  // Files already loaded in the explorer tree.
  const files: Cmd[] = Object.values(tree).flat().filter((e) => !e.isDir).slice(0, 400).map((e) => ({
    id: `file:${e.path}`, group: 'Go to file', label: e.name, run: () => openFile(e.path),
  }));
  return [...base, ...models, ...files];
}

export function CommandPalette() {
  const open = useStore((s) => s.paletteOpen);
  const commands = useCommands();
  const [q, setQ] = useState('');
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => { if (open) { setQ(''); setSel(0); setTimeout(() => input.current?.focus(), 0); } }, [open]);

  const results = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = commands.filter((c) => words.every((w) => `${c.group} ${c.label}`.toLowerCase().includes(w)));
    return words.length ? hits.slice(0, 60) : hits.filter((c) => c.group !== 'Go to file').slice(0, 60);
  }, [q, commands]);

  useEffect(() => { list.current?.querySelector(`[data-i="${sel}"]`)?.scrollIntoView({ block: 'nearest' }); }, [sel]);

  if (!open) return null;
  const run = (c?: Cmd) => { if (!c) return; toggle.palette(false); void c.run(); };
  let lastGroup = '';
  return (
    <div className="fixed inset-0 z-[70] flex justify-center bg-black/40 pt-[12vh]" onMouseDown={() => toggle.palette(false)}>
      <div className="glass rise h-fit w-[560px] max-w-[92vw] overflow-hidden rounded-xl border border-line-2" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 border-b border-line px-3">
          <Search size={15} className="text-fg-3" />
          <input
            ref={input}
            value={q}
            onChange={(e) => { setQ(e.target.value); setSel(0); }}
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown') { e.preventDefault(); setSel((s) => Math.min(s + 1, results.length - 1)); }
              if (e.key === 'ArrowUp') { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); }
              if (e.key === 'Enter') { e.preventDefault(); run(results[sel]); }
              if (e.key === 'Escape') toggle.palette(false);
            }}
            placeholder="Type a command, a file name or a model…"
            className="h-11 flex-1 bg-transparent text-[13.5px] outline-none placeholder:text-fg-3"
          />
        </div>
        <div ref={list} className="max-h-[52vh] overflow-y-auto py-1">
          {results.length === 0 && <div className="px-4 py-3 text-fg-3">No matching commands</div>}
          {results.map((c, i) => {
            const header = c.group !== lastGroup ? (lastGroup = c.group) : null;
            return (
              <div key={c.id}>
                {header && <div className="px-4 pb-1 pt-2 text-[10.5px] font-semibold uppercase tracking-wider text-fg-3">{header}</div>}
                <button
                  data-i={i}
                  onMouseMove={() => setSel(i)}
                  onClick={() => run(c)}
                  className={clsx('flex w-full items-center px-4 py-1.5 text-left text-[13px]', i === sel ? 'bg-accent-soft text-fg' : 'text-fg-2')}
                >
                  <span className="flex-1 truncate">{c.label}</span>
                  {c.keys && <kbd>{c.keys}</kbd>}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
