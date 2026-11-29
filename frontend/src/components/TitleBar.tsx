import { useEffect, useRef, useState } from 'react';
import clsx from 'clsx';
import { Check, ChevronDown, ChevronRight, Cpu, Monitor, Moon, PanelBottom, PanelLeft, PanelRight, Search, Settings2, Sun } from 'lucide-react';
import {
  addFiles, addFolderToQueue, clearQueue, closeTab, closeWorkspace, commitFixes, debugActive, debugFiles,
  debugWorkspace, exportReport, loadChangedFiles, newSession, openWorkspace, revertLast, setTheme, toast, toggle,
  useLocalModel, useModel, useStore,
} from '../store';
import { bridge } from '../lib/bridge';
import { IconButton, Kbd } from './ui';
import { Logo } from './Logo';
import { mod } from '../lib/util';
import type { Theme } from '../lib/types';

export function useWindowState() {
  const ready = useStore((s) => s.ready); // the bridge is only available after startup
  const [state, setState] = useState({ frameless: false, maximized: false });
  useEffect(() => {
    if (!ready) return;
    const sync = () => { bridge.windowInfo().then(setState).catch(() => {}); };
    sync();
    // Re-check after resizes (Windows snap, Win+Up, our own maximize) so the button icon stays right.
    let timer = 0;
    const onResize = () => { clearTimeout(timer); timer = window.setTimeout(sync, 250); };
    window.addEventListener('resize', onResize);
    return () => { clearTimeout(timer); window.removeEventListener('resize', onResize); };
  }, [ready]);
  const toggleMaximize = async () => {
    const maximized = await bridge.windowToggleMaximize();
    setState((s) => ({ ...s, maximized }));
  };
  return { ...state, toggleMaximize };
}

export function TitleBar({ win }: { win: ReturnType<typeof useWindowState> }) {
  const workspace = useStore((s) => s.workspace);
  const { sidebar, panel, agentPanel } = useStore((s) => s);
  const theme = useStore((s) => s.settings?.theme ?? 'system');
  const nextTheme: Record<Theme, Theme> = { system: 'dark', dark: 'light', light: 'system' };
  const ThemeIcon = theme === 'dark' ? Moon : theme === 'light' ? Sun : Monitor;
  const maximize = () => { if (win.frameless) void win.toggleMaximize(); };

  return (
    <header className="flex h-10 shrink-0 items-stretch border-b border-line bg-bg-2">
      {/* Brand: also a drag handle for the window */}
      <div className="pywebview-drag-region flex items-center gap-2.5 pl-3.5 pr-3" onDoubleClick={maximize}>
        <Logo size={24} className="pointer-events-none drop-shadow-[0_1px_3px_rgba(110,100,250,0.35)]" />
        <span className="pointer-events-none text-[13px] font-bold tracking-[0.16em] text-fg">WOLF CODE</span>
      </div>

      <MenuBar />

      {/* Empty title bar space drags the window; double-click maximizes. */}
      <div className="pywebview-drag-region flex min-w-0 flex-1 items-center justify-center px-3" onDoubleClick={maximize}>
        <button
          onClick={() => toggle.palette(true)}
          className="flex h-[26px] w-full max-w-[420px] items-center gap-2 rounded-md border border-line-2 bg-bg-3/60 px-2.5 text-[12px] text-fg-3 transition-colors hover:border-fg-3/40 hover:text-fg-2"
        >
          <Search size={13} />
          <span className="flex-1 truncate text-left">{workspace ? workspace.name : 'Search commands, files, models'}</span>
          <Kbd keys={`${mod} K`} />
        </button>
      </div>

      <div className="flex items-center gap-0.5 pr-1.5">
        <ModelPicker />
        <span className="mx-1 h-4 w-px bg-line-2" />
        <IconButton label={`Toggle sidebar (${mod}+B)`} active={sidebar} onClick={toggle.sidebar}><PanelLeft size={15} /></IconButton>
        <IconButton label={`Toggle panel (${mod}+J)`} active={panel} onClick={toggle.panel}><PanelBottom size={15} /></IconButton>
        <IconButton label={`Toggle agent (${mod}+L)`} active={agentPanel} onClick={toggle.agent}><PanelRight size={15} /></IconButton>
        <span className="mx-1 h-4 w-px bg-line-2" />
        <IconButton label={`Theme: ${theme} (click to change)`} onClick={() => setTheme(nextTheme[theme])}><ThemeIcon size={15} /></IconButton>
        <IconButton label={`Settings (${mod}+,)`} onClick={() => toggle.settings('models')}><Settings2 size={15} /></IconButton>
      </div>

      {win.frameless && <WindowControls maximized={win.maximized} onMaximize={maximize} />}
    </header>
  );
}

// ---------------- menu bar ----------------

type Item = { label: string; keys?: string; run?: () => unknown; checked?: boolean; disabled?: boolean; sub?: Item[] } | 'sep';

function useMenus(): { label: string; items: Item[] }[] {
  const s = useStore();
  const theme = s.settings?.theme ?? 'system';
  const hasFix = Object.values(s.analyses).some((a) => a.status === 'done' && a.result?.hunks.length);
  return [
    {
      label: 'File',
      items: [
        { label: 'Open Folder…', keys: `${mod}+O`, run: openWorkspace },
        { label: 'Close Folder', run: closeWorkspace, disabled: !s.workspace },
        'sep',
        { label: 'Add Files to Queue…', run: addFiles },
        { label: "Add Folder's Code Files to Queue…", run: addFolderToQueue },
        { label: 'Clear Queue', run: clearQueue, disabled: !s.queue.length },
        'sep',
        { label: 'Export Report…', run: exportReport },
        'sep',
        { label: 'Settings', keys: `${mod}+,`, run: () => toggle.settings('models') },
        'sep',
        { label: 'Close Tab', keys: `${mod}+W`, run: () => closeTab(s.activeTab) },
        { label: 'Exit', run: () => bridge.windowClose() },
      ],
    },
    {
      label: 'Edit',
      items: [
        { label: 'Command Palette…', keys: `${mod}+K`, run: () => toggle.palette(true) },
        { label: 'Find in File', keys: `${mod}+F`, run: () => toast('Click in the editor, then press Ctrl+F', 'info') },
        'sep',
        { label: 'Revert Last Fix', run: revertLast, disabled: !s.undoCount },
        { label: 'New Session', run: newSession },
      ],
    },
    {
      label: 'View',
      items: [
        { label: 'Explorer', keys: `${mod}+Shift+E`, run: () => toggle.view('explorer') },
        { label: 'Source Control', keys: `${mod}+Shift+G`, run: () => toggle.view('scm') },
        'sep',
        { label: 'Sidebar', keys: `${mod}+B`, checked: s.sidebar, run: toggle.sidebar },
        { label: 'Bottom Panel', keys: `${mod}+J`, checked: s.panel, run: toggle.panel },
        { label: 'Agent Panel', keys: `${mod}+L`, checked: s.agentPanel, run: toggle.agent },
        'sep',
        { label: 'Problems', run: () => toggle.panelTab('problems') },
        { label: 'Output', run: () => toggle.panelTab('output') },
        'sep',
        {
          label: 'Theme', sub: [
            { label: 'Match System', checked: theme === 'system', run: () => setTheme('system') },
            { label: 'Dark', checked: theme === 'dark', run: () => setTheme('dark') },
            { label: 'Light', checked: theme === 'light', run: () => setTheme('light') },
          ],
        },
      ],
    },
    {
      label: 'Agent',
      items: [
        { label: 'Debug Active File', keys: `${mod}+Enter`, run: debugActive, disabled: !!s.running },
        { label: 'Debug Queue', run: () => debugFiles(s.queue.map((f) => f.path)), disabled: !s.queue.length || !!s.running },
        { label: 'Debug Whole Folder', run: debugWorkspace, disabled: !s.workspace || !!s.running },
        'sep',
        { label: 'Ask the Agent…', keys: `${mod}+L`, run: () => { useStore.setState({ agentPanel: true }); setTimeout(() => document.getElementById('agent-input')?.focus(), 30); } },
        { label: 'Review Pending Fixes', run: () => toggle.panelTab('problems'), disabled: !hasFix },
        'sep',
        { label: 'Models & API Keys…', run: () => toggle.settings('models') },
        { label: 'Local Models & GPU…', run: () => toggle.settings('local') },
        { label: 'Analysis Settings…', run: () => toggle.settings('analysis') },
      ],
    },
    {
      label: 'Git',
      items: [
        { label: 'Queue Changed Files Only', run: loadChangedFiles, disabled: !s.git },
        { label: 'Commit Fixes to a New Branch', run: commitFixes, disabled: !s.commitCount },
        { label: 'Revert Last Fix', run: revertLast, disabled: !s.undoCount },
      ],
    },
    {
      label: 'Help',
      items: [
        { label: 'All Commands & Shortcuts', keys: `${mod}+K`, run: () => toggle.palette(true) },
        { label: 'Get an API Key…', run: () => toggle.settings('models') },
        { label: 'Which Local Model Fits My PC?', run: () => toggle.settings('local') },
        'sep',
        { label: `About Wolf Code ${s.version}`, run: () => toast(`Wolf Code ${s.version}`, 'info') },
      ],
    },
  ];
}

function MenuBar() {
  const menus = useMenus();
  // ?menu=File opens a menu on load (screenshots of the browser mock).
  const [open, setOpen] = useState<string | null>(() => new URLSearchParams(location.search).get('menu'));
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(null); };
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(null); };
    window.addEventListener('mousedown', close);
    window.addEventListener('keydown', key);
    return () => { window.removeEventListener('mousedown', close); window.removeEventListener('keydown', key); };
  }, [open]);

  return (
    <nav ref={ref} className="flex items-stretch" aria-label="Menu">
      {menus.map((m) => (
        <div key={m.label} className="relative flex">
          <button
            onClick={() => setOpen(open === m.label ? null : m.label)}
            onMouseEnter={() => { if (open) setOpen(m.label); }}
            className={clsx('my-1.5 rounded-md px-2.5 text-[13px] transition-colors', open === m.label ? 'bg-bg-4 text-fg' : 'text-fg-2 hover:bg-bg-3 hover:text-fg')}
          >
            {m.label}
          </button>
          {open === m.label && <Dropdown items={m.items} onDone={() => setOpen(null)} />}
        </div>
      ))}
    </nav>
  );
}

function Dropdown({ items, onDone, nested }: { items: Item[]; onDone: () => void; nested?: boolean }) {
  const [sub, setSub] = useState<string | null>(null);
  return (
    <div className={clsx('glass rise absolute z-[90] min-w-[250px] rounded-lg border border-line-2 p-1', nested ? 'left-full top-[-5px] ml-1' : 'left-0 top-[calc(100%-2px)]')}>
      {items.map((it, i) => it === 'sep' ? <div key={i} className="mx-2 my-1 h-px bg-line" /> : (
        <div key={it.label} className="relative" onMouseEnter={() => setSub(it.sub ? it.label : null)}>
          <button
            disabled={it.disabled}
            onClick={() => { if (it.sub) return setSub(it.label); onDone(); void it.run?.(); }}
            className="flex h-7 w-full items-center gap-2 rounded-md pl-2 pr-2.5 text-left text-[12.5px] text-fg hover:bg-accent-soft disabled:text-fg-3 disabled:hover:bg-transparent"
          >
            <span className="w-3.5 shrink-0">{it.checked && <Check size={13} className="text-accent" />}</span>
            <span className="flex-1 whitespace-nowrap">{it.label}</span>
            {it.keys && <span className="pl-6 text-[11.5px] text-fg-3">{it.keys}</span>}
            {it.sub && <ChevronRight size={13} className="text-fg-3" />}
          </button>
          {it.sub && sub === it.label && <Dropdown items={it.sub} onDone={onDone} nested />}
        </div>
      ))}
    </div>
  );
}

// ---------------- window buttons (Windows, frameless) ----------------

function WindowControls({ maximized, onMaximize }: { maximized: boolean; onMaximize: () => void }) {
  const btn = 'flex w-[46px] items-center justify-center text-fg-2 transition-colors';
  return (
    <div className="flex items-stretch">
      <button className={clsx(btn, 'hover:bg-bg-4 hover:text-fg')} title="Minimize" onClick={() => bridge.windowMinimize()}>
        <svg width="10" height="10" viewBox="0 0 10 10"><path d="M0 5h10" stroke="currentColor" strokeWidth="1" /></svg>
      </button>
      <button className={clsx(btn, 'hover:bg-bg-4 hover:text-fg')} title={maximized ? 'Restore' : 'Maximize'} onClick={onMaximize}>
        {maximized ? (
          <svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" strokeWidth="1">
            <rect x="0.5" y="2.5" width="7" height="7" /><path d="M2.5 2.5V0.5h7v7h-2" />
          </svg>
        ) : (
          <svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" strokeWidth="1"><rect x="0.5" y="0.5" width="9" height="9" /></svg>
        )}
      </button>
      <button className={clsx(btn, 'hover:bg-[#e81123] hover:text-white')} title="Close" onClick={() => bridge.windowClose()}>
        <svg width="10" height="10" viewBox="0 0 10 10" stroke="currentColor" strokeWidth="1.1"><path d="M0 0l10 10M10 0L0 10" /></svg>
      </button>
    </div>
  );
}

/** Invisible handles on the window edges for resizing the frameless window. */
export function ResizeEdges() {
  const pending = useRef<number[] | null>(null);
  const busy = useRef(false);

  const flush = async () => {
    if (busy.current || !pending.current) return;
    busy.current = true;
    const [x, y, w, h] = pending.current;
    pending.current = null;
    await bridge.windowSetBounds(x, y, w, h).catch(() => {});
    busy.current = false;
    if (pending.current) void flush();
  };

  const start = (dir: string) => (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    const dpr = window.devicePixelRatio || 1;
    const sx = e.screenX, sy = e.screenY;
    const b = { x: window.screenX, y: window.screenY, w: window.outerWidth, h: window.outerHeight };
    const MIN_W = 1000, MIN_H = 640;
    const move = (ev: PointerEvent) => {
      const dx = ev.screenX - sx, dy = ev.screenY - sy;
      let { x, y, w, h } = b;
      if (dir.includes('e')) w = Math.max(MIN_W, b.w + dx);
      if (dir.includes('s')) h = Math.max(MIN_H, b.h + dy);
      if (dir.includes('w')) { w = Math.max(MIN_W, b.w - dx); x = b.x + b.w - w; }
      if (dir.includes('n')) { h = Math.max(MIN_H, b.h - dy); y = b.y + b.h - h; }
      pending.current = [x, y, w, h].map((v) => Math.round(v * dpr));
      void flush();
    };
    const up = () => { el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', up); };
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
  };

  const edges: [string, string][] = [
    ['n', 'top-0 left-2 right-2 h-[4px] cursor-ns-resize'], ['s', 'bottom-0 left-2 right-2 h-[4px] cursor-ns-resize'],
    ['w', 'left-0 top-2 bottom-2 w-[4px] cursor-ew-resize'], ['e', 'right-0 top-2 bottom-2 w-[4px] cursor-ew-resize'],
    ['nw', 'top-0 left-0 h-2 w-2 cursor-nwse-resize'], ['se', 'bottom-0 right-0 h-2 w-2 cursor-nwse-resize'],
    ['ne', 'top-0 right-0 h-2 w-2 cursor-nesw-resize'], ['sw', 'bottom-0 left-0 h-2 w-2 cursor-nesw-resize'],
  ];
  return <>{edges.map(([dir, cls]) => <div key={dir} onPointerDown={start(dir)} className={clsx('fixed z-[100]', cls)} />)}</>;
}

/** Quick switch between the providers that have a key (or are local) and their models. */
export function ModelPicker({ compact = false }: { compact?: boolean }) {
  const status = useStore((s) => s.status);
  const providers = useStore((s) => s.providers);
  const localScan = useStore((s) => s.localScan);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    window.addEventListener('mousedown', close);
    return () => window.removeEventListener('mousedown', close);
  }, [open]);

  const usable = providers.filter((p) => p.configured && !p.local);
  const localReady = (localScan?.models ?? []).filter((m) => m.status === 'ready').slice(0, 8);
  const localOther = (localScan?.models.length ?? 0) - localReady.length;
  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen(!open)}
        className={clsx('flex h-[26px] items-center gap-1.5 rounded-md px-2 text-[12px] text-fg-2 transition-colors hover:bg-bg-3 hover:text-fg', open && 'bg-bg-3 text-fg')}
        title="Model"
      >
        <span className={clsx('h-1.5 w-1.5 rounded-full', status?.ready ? 'bg-green' : status ? 'bg-amber' : 'bg-fg-3')} />
        <span className="max-w-[180px] truncate font-medium">{status?.model ?? '…'}</span>
        {!compact && status && <span className="text-fg-3">{status.providerName}</span>}
        <ChevronDown size={12} className="text-fg-3" />
      </button>
      {open && (
        <div className={clsx('glass rise absolute z-50 w-[300px] overflow-hidden rounded-lg border border-line-2 py-1', compact ? 'bottom-[30px] left-0' : 'right-0 top-[30px]')}>
          {usable.length === 0 && localReady.length === 0 && <div className="px-3 py-2 text-fg-3">No provider set up yet.</div>}
          {localReady.length > 0 && (
            <div className="py-1">
              <div className="flex items-center gap-1.5 px-3 pb-0.5 pt-1 text-[10.5px] font-semibold uppercase tracking-wider text-fg-3">
                <Cpu size={11} />On this PC
              </div>
              {localReady.map((m) => {
                const active = status?.local && status?.model === m.model;
                return (
                  <button
                    key={m.key}
                    onClick={() => { setOpen(false); void useLocalModel(m); }}
                    className="flex w-full items-center gap-2 px-3 py-1 text-left text-[12.5px] hover:bg-accent-soft"
                  >
                    <span className="w-3.5">{active && <Check size={13} className="text-accent" />}</span>
                    <span className="min-w-0 flex-1 truncate">{m.model}</span>
                    <span className="shrink-0 text-[11px] text-fg-3">{m.fit === 'gpu' ? 'GPU' : m.fit === 'split' ? 'GPU+RAM' : m.fit === 'cpu' ? 'CPU' : ''}</span>
                  </button>
                );
              })}
              {localOther > 0 && (
                <button onClick={() => { setOpen(false); toggle.settings('local'); }} className="w-full px-3 py-1 pl-[34px] text-left text-[12px] text-fg-3 hover:text-fg">
                  {localOther} more found, set up in Settings…
                </button>
              )}
            </div>
          )}
          {usable.map((p) => (
            <div key={p.id} className="py-1">
              <div className="px-3 pb-0.5 pt-1 text-[10.5px] font-semibold uppercase tracking-wider text-fg-3">{p.name}</div>
              {Array.from(new Set([p.model, ...p.suggestedModels])).filter(Boolean).slice(0, 5).map((m) => {
                const active = status?.provider === p.id && status?.model === m;
                return (
                  <button
                    key={m}
                    onClick={() => { setOpen(false); void useModel(p.id, m); }}
                    className="flex w-full items-center gap-2 px-3 py-1 text-left text-[12.5px] hover:bg-accent-soft"
                  >
                    <span className="w-3.5">{active && <Check size={13} className="text-accent" />}</span>
                    <span className="truncate">{m}</span>
                  </button>
                );
              })}
            </div>
          ))}
          <div className="mt-1 border-t border-line px-1 pt-1">
            <button onClick={() => { setOpen(false); toggle.settings('models'); }} className="w-full rounded px-2 py-1.5 text-left text-[12.5px] text-fg-2 hover:bg-bg-3 hover:text-fg">
              Add a provider or API key…
            </button>
            <button onClick={() => { setOpen(false); toggle.settings('local'); }} className="w-full rounded px-2 py-1.5 text-left text-[12.5px] text-fg-2 hover:bg-bg-3 hover:text-fg">
              Local models for this PC…
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
