import { Bug, Command, Cpu, Download, FilePlus, FolderOpen, KeyRound } from 'lucide-react';
import { addFiles, debugActive, openSetup, openWorkspace, toggle, useStore } from '../store';
import { mod } from '../lib/util';
import { Logo } from './Logo';

export function Welcome() {
  const status = useStore((s) => s.status);
  const version = useStore((s) => s.version);
  const actions = [
    { icon: FolderOpen, label: 'Open folder…', keys: `${mod} O`, run: openWorkspace },
    { icon: FilePlus, label: 'Add files to queue…', keys: '', run: addFiles },
    { icon: Bug, label: 'Debug active file or queue', keys: `${mod} ↵`, run: debugActive },
    { icon: KeyRound, label: 'Add an API key', keys: `${mod} ,`, run: () => toggle.settings('models') },
    { icon: Cpu, label: 'Local models for this PC', keys: '', run: () => toggle.settings('local') },
    { icon: Download, label: 'Set up local AI', keys: '', run: openSetup },
    { icon: Command, label: 'All commands', keys: `${mod} K`, run: () => toggle.palette(true) },
  ];
  // Using a local model that isn't there yet (no Ollama, not running): setup fixes it, not Settings.
  const fixStatus = status?.local && status.provider === 'ollama' ? openSetup : () => toggle.settings('models');
  return (
    <div className="flex h-full items-center justify-center overflow-auto">
      <div className="flex w-full max-w-[560px] flex-col items-center px-8 py-10">
        <Wolf />
        <h1 className="mt-5 text-[22px] font-semibold tracking-tight">Ready to debug</h1>
        <p className="mt-1.5 text-center text-[13px] text-fg-2">
          Open a project, and the agent finds bugs and proposes fixes you review side by side. Nothing is written until you accept.
        </p>
        {status && !status.ready && (
          <button onClick={() => void fixStatus()} className="mt-4 rounded-md border border-amber/40 bg-amber-soft px-3 py-1.5 text-[12.5px] text-amber hover:border-amber">
            {status.message} →
          </button>
        )}
        <div className="mt-8 grid w-full grid-cols-2 gap-1.5">
          {actions.map((a) => (
            <button key={a.label} onClick={() => void a.run()}
              className="flex items-center gap-2.5 rounded-md border border-line px-3 py-2.5 text-left text-[12.5px] text-fg-2 transition-colors hover:border-line-2 hover:bg-bg-2 hover:text-fg">
              <a.icon size={15} className="shrink-0 text-accent" />
              <span className="flex-1">{a.label}</span>
              {a.keys && <kbd>{a.keys}</kbd>}
            </button>
          ))}
        </div>
        <p className="mt-8 text-[11.5px] text-fg-3">Wolf Code {version}</p>
      </div>
    </div>
  );
}

/** The logo, with a soft glow that pulses while the agent is working. */
function Wolf() {
  const busy = useStore((s) => !!s.running);
  return (
    <div className="relative">
      <div className={`absolute inset-2 rounded-[28px] bg-[#7c3aed] blur-2xl ${busy ? 'animate-pulse opacity-60' : 'opacity-30'}`} />
      <Logo size={92} className="relative" />
    </div>
  );
}
