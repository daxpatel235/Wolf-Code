import { useEffect, useState } from 'react';
import clsx from 'clsx';
import { Check, CircleAlert, Cloud, Cpu, Download, FolderOpen, MonitorCog, X } from 'lucide-react';
import { bridge } from '../lib/bridge';
import type { Recommendation, SetupInfo, SetupJob } from '../lib/types';
import {
  cancelSetupJob, closeSetup, installOllama, openWorkspace, pullModel, refreshSetup, toast, toggle, useModel, useStore,
} from '../store';
import { Logo } from './Logo';
import { Badge, Button, Spinner } from './ui';

const bytes = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(n / 1e6))} MB`);

/**
 * First-launch setup, for people with no AI engine yet: install Ollama (download with progress,
 * no admin), download a model that fits the PC, or use LM Studio / a cloud key instead.
 * Opens on its own once; afterwards from the Welcome screen, Settings and the command palette.
 */
export function SetupModal() {
  const open = useStore((s) => s.setupOpen);
  const info = useStore((s) => s.setup);
  const current = useStore((s) => s.setupJob);
  const [chosen, setChosen] = useState('');
  const [openedAt, setOpenedAt] = useState(0);
  useEffect(() => { if (open) { setChosen(''); setOpenedAt(Date.now() / 1000 - 1); void refreshSetup(); } }, [open]);
  if (!open) return null;

  // A job that finished before this window opened (an earlier visit) is history: don't show its result.
  const job = current && (!current.finished || current.startedAt >= openedAt) ? current : null;
  const working = !!job && !job.finished;
  const lastError = job?.finished && !job.ok && !job.cancelled ? job : null;
  const pulled = job?.finished && job.ok && job.kind === 'pull' ? job.model ?? '' : '';
  const ready = chosen || pulled;
  const step = !info ? 0 : !info.ollama.installed || (working && job.kind === 'install') ? 1 : ready ? 3 : 2;

  let body: React.ReactNode;
  if (!info) body = <div className="flex items-center gap-2 py-10 text-fg-3"><Spinner /> Checking this computer…</div>;
  else if (working) body = <JobProgress job={job} />;
  else if (ready) body = <Ready model={ready} info={info} />;
  else if (!info.ollama.installed) body = <EngineStep info={info} error={lastError?.kind === 'install' ? lastError.error : ''} />;
  else if (!info.ollama.running) body = <StartStep />;
  else body = <ModelStep info={info} error={lastError?.kind === 'pull' ? lastError.error : ''} onUse={setChosen} />;

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/55 p-6 backdrop-blur-[2px]" data-setup>
      <div className="rise flex max-h-[90vh] w-[min(680px,94vw)] flex-col overflow-hidden rounded-xl border border-line-2 bg-bg shadow-pop">
        <div className="flex h-12 shrink-0 items-center gap-2.5 border-b border-line px-5">
          <Logo size={22} />
          <h2 className="text-[14px] font-semibold">Set up Wolf Code</h2>
          <Steps step={step} />
          <span className="flex-1" />
          <button className="rounded-md p-1 text-fg-3 hover:bg-bg-3 hover:text-fg" onClick={() => void closeSetup()}
            title={working ? 'Close: the download continues in the background' : 'Close'}>
            <X size={16} />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4 text-[12.5px]">{body}</div>
      </div>
    </div>
  );
}

function Steps({ step }: { step: number }) {
  if (!step) return null;
  return (
    <div className="ml-3 flex items-center gap-1.5 text-[11.5px] text-fg-3">
      {['AI engine', 'Model', 'Ready'].map((label, i) => (
        <span key={label} className="flex items-center gap-1.5">
          {i > 0 && <span>›</span>}
          <span className={clsx(step === i + 1 && 'font-medium text-fg', step > i + 1 && 'text-green')}>{label}</span>
        </span>
      ))}
    </div>
  );
}

function ErrorBox({ text }: { text: string }) {
  if (!text) return null;
  return (
    <div className="mb-3 flex items-start gap-2 rounded-lg border border-red/40 bg-red-soft px-3 py-2 text-red">
      <CircleAlert size={14} className="mt-px shrink-0" /><span>{text}</span>
    </div>
  );
}

function Option({ icon: Icon, title, recommended, children, action }: {
  icon: typeof Cpu; title: string; recommended?: boolean; children: React.ReactNode; action: React.ReactNode;
}) {
  return (
    <div className={clsx('flex items-start gap-3 rounded-lg border px-3.5 py-3', recommended ? 'border-accent/50 bg-accent-soft/40' : 'border-line')}>
      <Icon size={18} className={clsx('mt-0.5 shrink-0', recommended ? 'text-accent' : 'text-fg-3')} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 font-medium">{title}{recommended && <Badge tone="accent">Recommended</Badge>}</div>
        <div className="mt-0.5 text-fg-2">{children}</div>
      </div>
      <div className="shrink-0 self-center">{action}</div>
    </div>
  );
}

// ---- step 1: an AI engine ----

function EngineStep({ info, error }: { info: SetupInfo; error: string }) {
  const [size, setSize] = useState<number | null>(null);
  useEffect(() => { void bridge.setupDownloadSize().then(setSize).catch(() => setSize(null)); }, []);
  const where = info.accelerator ? `your ${info.accelerator}` : 'this computer';
  return (
    <div className="space-y-3">
      <p className="text-fg-2">
        Wolf Code uses an AI model to find bugs and propose fixes. No AI engine was found on this computer. Choose how to run one:
      </p>
      <ErrorBox text={error} />
      <Option icon={Cpu} recommended title="Run AI on this computer"
        action={info.canInstall
          ? <Button variant="primary" icon={<Download size={13} />} onClick={() => void installOllama()}>{error ? 'Try again' : 'Install Ollama'}</Button>
          : <a href="https://ollama.com/download" target="_blank" rel="noreferrer"><Button variant="primary">Get Ollama</Button></a>}>
        Installs <b>Ollama</b>, the free engine that runs open models on {where}. Your code never leaves this computer, and it works offline.
        <div className="mt-1 text-[11.5px] text-fg-3">
          {size ? `${bytes(size)} download` : 'Download'} from Ollama's official release, checked before it runs · installs for your user,
          no admin needed · {info.installLocation}
        </div>
      </Option>
      <Option icon={MonitorCog} title={info.lmstudio ? 'Use LM Studio (found on this computer)' : 'I use LM Studio or another local server'}
        action={<Button onClick={() => { void closeSetup(); toggle.settings('local'); }}>Choose a model</Button>}>
        Start LM Studio's local server, then pick one of its models in Settings → Local AI &amp; GPU.
      </Option>
      <Option icon={Cloud} title="Use a cloud model with my API key"
        action={<Button onClick={() => { void closeSetup(); toggle.settings('models'); }}>Add a key</Button>}>
        Claude, GPT, Gemini and others. The code you debug is sent to the provider you choose.
      </Option>
      <Footer />
    </div>
  );
}

function Footer() {
  return (
    <div className="flex items-center justify-between pt-2 text-[11.5px] text-fg-3">
      <span>You can open this again from the Welcome screen.</span>
      <Button variant="ghost" size="sm" onClick={() => void closeSetup()}>Skip for now</Button>
    </div>
  );
}

function StartStep() {
  const [busy, setBusy] = useState(false);
  const start = async () => {
    setBusy(true);
    const res = await bridge.startLocalRuntime('ollama').catch((e: unknown) => ({ success: false, error: String(e) }));
    if (!res.success) toast(res.error || 'Could not start Ollama', 'error');
    await refreshSetup();
    setBusy(false);
  };
  return (
    <div className="space-y-3">
      <Option icon={Cpu} title="Ollama is installed but not running"
        action={<Button variant="primary" onClick={() => void start()} icon={busy ? <Spinner size={11} /> : undefined}>Start Ollama</Button>}>
        Wolf Code starts it in the background and stops it again when you close Wolf Code.
      </Option>
      <Footer />
    </div>
  );
}

// ---- step 2: a model ----

/** Models worth offering: the picks first, then the rest that run well here. */
function suggestions(recs: Recommendation[]) {
  const ok = recs.filter((r) => r.fit === 'gpu' || r.fit === 'split' || (r.fit === 'cpu' && r.speed === 'medium'));
  const rank = (r: Recommendation) => (r.pick === 'fast' ? 0 : r.pick === 'quality' ? 1 : 2);
  return [...ok].sort((a, b) => rank(a) - rank(b) || b.quality - a.quality).slice(0, 5);
}

function fitText(r: Recommendation) {
  if (r.fit === 'gpu') return <Badge tone="green">Fits on GPU · fast</Badge>;
  if (r.fit === 'split') return <Badge tone="amber">GPU + RAM · medium</Badge>;
  return <Badge tone="amber">CPU · usable</Badge>;
}

function ModelStep({ info, error, onUse }: { info: SetupInfo; error: string; onUse: (model: string) => void }) {
  const have = info.ollama.models;
  const recs = suggestions(info.recommendations).filter((r) => !have.some((m) => m === r.model || m === `${r.model}:latest`));
  const use = async (model: string) => { if (await useModel('ollama', model)) onUse(model); };
  return (
    <div className="space-y-4">
      <p className="text-fg-2">
        Ollama is running. Now pick the model Wolf Code should use{info.accelerator ? <> on your <b>{info.accelerator}</b></> : null}.
      </p>
      <ErrorBox text={error} />
      {have.length > 0 && (
        <div>
          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-3">Already downloaded</div>
          <div className="divide-y divide-line overflow-hidden rounded-lg border border-line">
            {have.map((m) => (
              <div key={m} className="flex items-center gap-3 px-3 py-2">
                <span className="flex-1 font-mono">{m}</span>
                <Button size="sm" variant="primary" onClick={() => void use(m)}>Use</Button>
              </div>
            ))}
          </div>
        </div>
      )}
      <div>
        <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-3">Recommended for this computer</div>
        <div className="divide-y divide-line overflow-hidden rounded-lg border border-line">
          {recs.map((r) => (
            <div key={r.model} className="flex items-center gap-3 px-3 py-2">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="font-mono">{r.model}</span>
                  {r.pick === 'fast' && <Badge tone="accent">Best fast pick</Badge>}
                  {r.pick === 'quality' && <Badge tone="accent">Best quality pick</Badge>}
                </div>
                <div className="text-[11.5px] text-fg-3">{r.note} · {r.sizeGB} GB download{r.maxTokS ? ` · up to ~${r.maxTokS} tok/s here` : ''}</div>
              </div>
              {fitText(r)}
              <Button size="sm" variant={r.pick === 'fast' ? 'primary' : 'secondary'} icon={<Download size={12} />} onClick={() => void pullModel(r.model)}>
                Download
              </Button>
            </div>
          ))}
          {recs.length === 0 && <div className="px-3 py-3 text-fg-3">No model runs well on this computer's hardware. A cloud model with your API key will work better.</div>}
        </div>
        <p className="mt-1.5 text-[11.5px] text-fg-3">Models are free. You can download others later in Settings → Local AI &amp; GPU.</p>
      </div>
      <Footer />
    </div>
  );
}

// ---- progress, and done ----

function JobProgress({ job }: { job: SetupJob }) {
  const title = job.kind === 'install' ? `Installing Ollama${job.version ? ` ${job.version}` : ''}` : `Downloading ${job.model}`;
  const measured = job.total > 0 && (job.phase === 'downloading' || job.phase === 'installing');
  const pct = measured ? Math.min(100, (job.done / job.total) * 100) : 0;
  let detail: string;
  if (job.phase === 'downloading') {
    const left = job.speed > 0 ? Math.max(0, (job.total - job.done) / job.speed) : 0;
    detail = `${bytes(job.done)} of ${bytes(job.total)}${job.speed ? ` · ${bytes(job.speed)}/s` : ''}`
      + (left >= 1 ? ` · about ${left >= 90 ? `${Math.round(left / 60)} min` : `${Math.round(left)} s`} left` : '');
  } else {
    detail = job.detail || {
      starting: 'Starting…', checking: 'Finding the latest Ollama release…', installing: 'Installing…',
      preparing: 'Starting the download…', finishing: 'Checking the download…',
    }[job.phase] || 'Working…';
  }
  const canCancel = job.phase === 'checking' || job.phase === 'downloading' || job.phase === 'preparing' || job.phase === 'starting';
  return (
    <div className="space-y-3 py-2" data-setup-job={job.kind}>
      <div className="flex items-center gap-2 text-[13px] font-medium"><Spinner size={13} />{title}</div>
      <div className="h-1.5 overflow-hidden rounded-full bg-bg-3">
        {measured ? <div className="h-full rounded-full bg-accent transition-all duration-500" style={{ width: `${pct}%` }} />
          : <div className="progress-indeterminate h-full" />}
      </div>
      <div className="flex items-center justify-between text-fg-2">
        <span>{detail}</span>
        {measured && <span className="tabular-nums text-fg-3">{Math.round(pct)}%</span>}
      </div>
      <div className="flex items-center justify-between pt-2 text-[11.5px] text-fg-3">
        <span>You can close this window: the download continues, and Wolf Code tells you when it's done.</span>
        {canCancel && <Button size="sm" variant="ghost" onClick={() => void cancelSetupJob()}>Cancel</Button>}
      </div>
    </div>
  );
}

function Ready({ model, info }: { model: string; info: SetupInfo }) {
  return (
    <div className="flex flex-col items-center py-6 text-center">
      <div className="flex h-11 w-11 items-center justify-center rounded-full bg-green-soft text-green"><Check size={22} /></div>
      <h3 className="mt-3 text-[15px] font-semibold">Wolf Code is ready</h3>
      <p className="mt-1 text-fg-2">
        Using <span className="font-mono">{model}</span>{info.accelerator ? ` on your ${info.accelerator}` : ''}, through Ollama. Everything runs on this computer.
      </p>
      <div className="mt-5 flex gap-2">
        <Button variant="primary" icon={<FolderOpen size={13} />} onClick={() => { void closeSetup(); void openWorkspace(); }}>Open a project folder</Button>
        <Button onClick={() => void closeSetup()}>Close</Button>
      </div>
    </div>
  );
}
