import clsx from 'clsx';
import { GitBranch, Wifi, WifiOff } from 'lucide-react';
import { refreshStatus, toggle, useStore } from '../store';
import { HardwareButton } from './HardwarePanel';
import { SeverityIcon, Spinner } from './ui';

export function StatusBar() {
  const status = useStore((s) => s.status);
  const git = useStore((s) => s.git);
  const analyses = useStore((s) => s.analyses);
  const cursor = useStore((s) => s.cursor);
  const running = useStore((s) => s.running);
  const version = useStore((s) => s.version);
  const tab = useStore((s) => s.tabs.find((t) => t.id === s.activeTab));

  let high = 0, other = 0;
  for (const a of Object.values(analyses)) {
    if (a.status !== 'done') continue;
    for (const e of a.result?.errors ?? []) e.severity === 'high' ? high++ : other++;
  }
  const item = 'flex h-full items-center gap-1 px-2 hover:bg-bg-4 hover:text-fg';
  return (
    <footer className="flex h-[22px] shrink-0 items-stretch justify-between border-t border-line bg-bg-2 text-[11.5px] text-fg-2">
      <div className="flex items-stretch">
        {git && <span className={item} title="Git branch"><GitBranch size={12} />{git.branch}</span>}
        <button className={item} onClick={() => toggle.panelTab('problems')} title="Problems">
          <SeverityIcon severity="high" size={12} />{high}
          <span className="ml-1"><SeverityIcon severity="medium" size={12} /></span>{other}
        </button>
        {running && <span className={item}><Spinner size={10} /> Debugging {running.done}/{running.total}</span>}
      </div>
      <div className="flex items-stretch">
        {cursor && tab?.kind === 'file' && <span className={item}>Ln {cursor.line}, Col {cursor.col}</span>}
        <HardwareButton className={item} />
        <button className={item} onClick={() => toggle.settings('models')} title={status?.message}>
          {status?.local ? 'Local' : status?.providerName} · {status?.model}
        </button>
        <button className={clsx(item, status && !status.ready && 'text-amber')} onClick={() => void refreshStatus()} title="Check connection">
          {status?.online === false ? <WifiOff size={12} /> : <Wifi size={12} />}
          {status ? (status.ready ? 'Ready' : status.message) : 'Starting…'}
        </button>
        <span className="flex items-center px-2 text-fg-3">v{version}</span>
      </div>
    </footer>
  );
}
