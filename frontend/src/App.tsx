import { useEffect, useState } from 'react';
import clsx from 'clsx';
import { ResizeEdges, TitleBar, useWindowState } from './components/TitleBar';
import { ActivityBar, Sidebar } from './components/Sidebar';
import { EditorArea } from './components/EditorArea';
import { AgentPanel } from './components/AgentPanel';
import { BottomPanel } from './components/BottomPanel';
import { StatusBar } from './components/StatusBar';
import { CommandPalette } from './components/CommandPalette';
import { SettingsModal } from './components/Settings';
import { SetupModal } from './components/Setup';
import { Toasts } from './components/Toasts';
import { closeTab, debugActive, openWorkspace, refreshHardware, toggle, useStore } from './store';

function usePersistent(key: string, initial: number) {
  const [v, setV] = useState(() => {
    try { return Number(localStorage.getItem(key)) || initial; } catch { return initial; }
  });
  useEffect(() => { try { localStorage.setItem(key, String(v)); } catch { /* ignore */ } }, [key, v]);
  return [v, setV] as const;
}

/** A thin drag handle between panes. */
function Splitter({ dir, onDrag }: { dir: 'x' | 'y'; onDrag: (delta: number) => void }) {
  const [active, setActive] = useState(false);
  return (
    <div
      onMouseDown={(e) => {
        e.preventDefault();
        setActive(true);
        let last = dir === 'x' ? e.clientX : e.clientY;
        const move = (ev: MouseEvent) => {
          const now = dir === 'x' ? ev.clientX : ev.clientY;
          onDrag(now - last);
          last = now;
        };
        const up = () => { setActive(false); window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); };
        window.addEventListener('mousemove', move);
        window.addEventListener('mouseup', up);
      }}
      className={clsx(
        'relative z-10 shrink-0 transition-colors',
        dir === 'x' ? '-mx-[2px] w-[4px] cursor-col-resize' : '-my-[2px] h-[4px] cursor-row-resize',
        active ? 'bg-accent' : 'hover:bg-accent/60',
      )}
    />
  );
}

export function App() {
  const ready = useStore((s) => s.ready);
  const { sidebar, panel, agentPanel } = useStore((s) => s);
  const [sideW, setSideW] = usePersistent('wolf-w-side', 260);
  const [agentW, setAgentW] = usePersistent('wolf-w-agent', 380);
  const [panelH, setPanelH] = usePersistent('wolf-h-panel', 200);
  const win = useWindowState();

  useEffect(() => { if (ready) void refreshHardware(); }, [ready]);
  useKeyboardShortcuts();

  // The second or so before the backend connects: just the window's background, no start screen.
  if (!ready) return <div className="h-full bg-bg" />;
  return (
    <div className="flex h-full flex-col">
      {win.frameless && !win.maximized && <ResizeEdges />}
      <TitleBar win={win} />
      <div className="flex min-h-0 flex-1">
        <ActivityBar />
        {sidebar && (
          <>
            <div style={{ width: sideW }} className="min-w-0 shrink-0 border-r border-line"><Sidebar /></div>
            <Splitter dir="x" onDrag={(d) => setSideW((w) => Math.min(520, Math.max(180, w + d)))} />
          </>
        )}
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="min-h-0 flex-1"><EditorArea /></div>
          {panel && (
            <>
              <Splitter dir="y" onDrag={(d) => setPanelH((h) => Math.min(600, Math.max(90, h - d)))} />
              <div style={{ height: panelH }} className="shrink-0"><BottomPanel /></div>
            </>
          )}
        </div>
        {agentPanel && (
          <>
            <Splitter dir="x" onDrag={(d) => setAgentW((w) => Math.min(700, Math.max(280, w - d)))} />
            <div style={{ width: agentW }} className="min-w-0 shrink-0 border-l border-line"><AgentPanel /></div>
          </>
        )}
      </div>
      <StatusBar />
      <CommandPalette />
      <SettingsModal />
      <SetupModal />
      <Toasts />
    </div>
  );
}

function useKeyboardShortcuts() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const k = e.key.toLowerCase();
      if (mod && !e.shiftKey && (k === 'k' || k === 'p')) { e.preventDefault(); toggle.palette(); }
      else if (mod && e.shiftKey && k === 'p') { e.preventDefault(); toggle.palette(true); }
      else if (mod && k === 'enter') { e.preventDefault(); void debugActive(); }
      else if (mod && !e.shiftKey && k === 'b') { e.preventDefault(); toggle.sidebar(); }
      else if (mod && k === 'j') { e.preventDefault(); toggle.panel(); }
      else if (mod && k === 'l') {
        e.preventDefault();
        useStore.setState({ agentPanel: true });
        setTimeout(() => document.getElementById('agent-input')?.focus(), 20);
      }
      else if (mod && k === ',') { e.preventDefault(); toggle.settings('models'); }
      else if (mod && !e.shiftKey && k === 'o') { e.preventDefault(); void openWorkspace(); }
      else if (mod && e.shiftKey && k === 'e') { e.preventDefault(); toggle.view('explorer'); }
      else if (mod && e.shiftKey && k === 'g') { e.preventDefault(); toggle.view('scm'); }
      else if (mod && k === 'w') { e.preventDefault(); closeTab(useStore.getState().activeTab); }
      else if (e.key === 'Escape' && useStore.getState().paletteOpen) toggle.palette(false);
    };
    window.addEventListener('keydown', onKey, true);
    // Files dropped outside a drop target must not navigate the window away from the app.
    const prevent = (e: DragEvent) => e.preventDefault();
    window.addEventListener('dragover', prevent);
    window.addEventListener('drop', prevent);
    return () => {
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('dragover', prevent);
      window.removeEventListener('drop', prevent);
    };
  }, []);
}
