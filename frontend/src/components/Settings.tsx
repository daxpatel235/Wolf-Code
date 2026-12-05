import { useEffect, useState } from 'react';
import clsx from 'clsx';
import {
  Check, ChevronRight, Copy, Cpu, Download, ExternalLink, FolderPlus, HardDrive, KeyRound, Monitor, Moon, Palette, Play, Plus,
  RefreshCw, ScanSearch, SlidersHorizontal, Sun, X, Zap,
} from 'lucide-react';
import { bridge } from '../lib/bridge';
import type { LocalModel, ProviderInfo, Recommendation, TestChoice, Theme } from '../lib/types';
import { plural } from '../lib/util';
import {
  addModelFolder, cancelSetupJob, openSetup, pullModel, refreshHardware, refreshLocalModels, refreshProviders, removeModelFolder,
  saveSettings, setTestPermission, setTheme, toast, toggle, useLocalModel, useModel, useStore, type SettingsSection,
} from '../store';
import { Badge, Button, Spinner, Toggle } from './ui';

const SECTIONS: { id: SettingsSection; label: string; icon: typeof KeyRound }[] = [
  { id: 'models', label: 'Models & API keys', icon: KeyRound },
  { id: 'local', label: 'Local AI & GPU', icon: Cpu },
  { id: 'analysis', label: 'Analysis', icon: SlidersHorizontal },
  { id: 'appearance', label: 'Appearance', icon: Palette },
];

export function SettingsModal() {
  const section = useStore((s) => s.settingsOpen);
  useEffect(() => {
    if (!section) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') toggle.settings(null); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [section]);
  if (!section) return null;
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/55 p-6 backdrop-blur-[2px]" onMouseDown={() => toggle.settings(null)}>
      {/* Solid, not glass: a large text-heavy dialog must stay readable. */}
      <div className="rise flex h-[min(640px,90vh)] w-[min(920px,94vw)] overflow-hidden rounded-xl border border-line-2 bg-bg shadow-pop" onMouseDown={(e) => e.stopPropagation()}>
        <nav className="flex w-[200px] shrink-0 flex-col gap-0.5 border-r border-line bg-bg-2 p-2">
          <div className="px-2 pb-2 pt-1 text-[13px] font-semibold">Settings</div>
          {SECTIONS.map((s) => (
            <button key={s.id} onClick={() => toggle.settings(s.id)}
              className={clsx('flex items-center gap-2 rounded-md px-2 py-1.5 text-left text-[12.5px]', section === s.id ? 'bg-accent-soft text-fg' : 'text-fg-2 hover:bg-bg-3 hover:text-fg')}>
              <s.icon size={14} className={section === s.id ? 'text-accent' : ''} />
              {s.label}
            </button>
          ))}
        </nav>
        <div className="flex min-w-0 flex-1 flex-col bg-bg">
          <div className="flex h-11 shrink-0 items-center justify-between border-b border-line px-5">
            <h2 className="text-[13.5px] font-semibold">{SECTIONS.find((s) => s.id === section)?.label}</h2>
            <button className="rounded-md p-1 text-fg-3 hover:bg-bg-3 hover:text-fg" onClick={() => toggle.settings(null)} title="Close (Esc)"><X size={16} /></button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
            {section === 'models' && <ModelsSection />}
            {section === 'local' && <LocalSection />}
            {section === 'analysis' && <AnalysisSection />}
            {section === 'appearance' && <AppearanceSection />}
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------------- Models & keys (bring your own key) ----------------

function ModelsSection() {
  const providers = useStore((s) => s.providers);
  const status = useStore((s) => s.status);
  const [open, setOpen] = useState<string | null>(status?.provider ?? null);
  useEffect(() => { void refreshProviders(); }, []);
  const cloud = providers.filter((p) => !p.local);
  const local = providers.filter((p) => p.local);
  return (
    <div className="space-y-5">
      <p className="text-[12.5px] text-fg-2">
        Bring your own key: paste a key from any provider and pick a model. Keys are stored only on this computer
        (in your user profile) and are never shown again. The active model is used for debugging and chat.
      </p>
      <Group title="Cloud providers">
        {cloud.map((p) => <ProviderRow key={p.id} p={p} active={status?.provider === p.id} open={open === p.id} onToggle={() => setOpen(open === p.id ? null : p.id)} />)}
      </Group>
      <Group title="Local (free, offline)">
        {local.map((p) => <ProviderRow key={p.id} p={p} active={status?.provider === p.id} open={open === p.id} onToggle={() => setOpen(open === p.id ? null : p.id)} />)}
      </Group>
    </div>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-3">{title}</div>
      <div className="divide-y divide-line overflow-hidden rounded-lg border border-line">{children}</div>
    </div>
  );
}

function ProviderRow({ p, active, open, onToggle }: { p: ProviderInfo; active: boolean; open: boolean; onToggle: () => void }) {
  const [key, setKey] = useState('');
  const [model, setModel] = useState(p.model);
  const [baseUrl, setBaseUrl] = useState(p.baseUrl);
  const [models, setModels] = useState<string[]>(p.suggestedModels);
  const [busy, setBusy] = useState<'' | 'save' | 'test' | 'models'>('');
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => setModel(p.model), [p.model]);

  const loadModels = async () => {
    setBusy('models');
    const res = await bridge.models(p.id);
    setModels(res.models);
    setBusy('');
    if (!res.success && res.error) setResult({ ok: false, text: res.error });
  };
  useEffect(() => { if (open && p.configured) void loadModels(); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    if (key && p.keyPrefix && !key.startsWith(p.keyPrefix)) {
      if (!confirm(`${p.name} keys usually start with "${p.keyPrefix}". Save it anyway?`)) return;
    }
    setBusy('save');
    const changes: Record<string, unknown> = { for_provider: p.id, model };
    if (key) changes.api_key = key;
    if (p.local) changes.base_url = baseUrl;
    const ok = await saveSettings(changes, false);
    setBusy('');
    if (ok) { setKey(''); setResult({ ok: true, text: 'Saved' }); void loadModels(); }
  };
  const test = async () => {
    setBusy('test');
    const res = await bridge.testProvider(p.id);
    setBusy('');
    setResult(res.success ? { ok: true, text: res.message ?? 'Connected' } : { ok: false, text: res.error ?? 'Failed' });
    if (res.success && res.models?.length) setModels(res.models);
  };
  const remove = async () => {
    if (!confirm(`Remove the saved ${p.name} key from this computer?`)) return;
    await saveSettings({ for_provider: p.id, clear_api_key: true }, false);
    toast(`${p.name} key removed`, 'success');
  };

  return (
    <div className={clsx(open && 'bg-bg-2/60')}>
      <button onClick={onToggle} className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-bg-2">
        <ChevronRight size={14} className={clsx('text-fg-3 transition-transform', open && 'rotate-90')} />
        <span className="w-[150px] text-[13px] font-medium">{p.name}</span>
        <span className="min-w-0 flex-1 truncate text-[12px] text-fg-3">{p.configured ? p.model : ''}</span>
        {active && <Badge tone="accent">Active</Badge>}
        {p.local ? <Badge tone="muted">No key needed</Badge>
          : p.hasKey ? <Badge tone="green"><Check size={10} />{p.keySource === 'environment' ? 'From environment' : `Key ${p.keyHint}`}</Badge>
          : <Badge tone="muted">Not set up</Badge>}
      </button>
      {open && (
        <div className="space-y-3 px-3 pb-3.5 pl-[38px]">
          {p.local ? (
            <Field label="Server URL" hint={p.id === 'ollama' ? 'Ollama must be running. See Local AI & GPU for models that fit this PC.' : 'Start the local server in LM Studio (Developer tab).'}>
              <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} className={inputCls} spellCheck={false} />
            </Field>
          ) : (
            <Field label="API key" hint={<>Get a key at <a href={p.keyUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-accent hover:underline">{p.keyUrl.replace(/^https?:\/\//, '').split('/')[0]}<ExternalLink size={10} /></a></>}>
              <input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" spellCheck={false}
                placeholder={p.hasKey ? `Saved (${p.keyHint}). Paste a new key to replace it` : `${p.keyPrefix || ''}…`} className={inputCls} />
            </Field>
          )}
          <Field label="Model" hint="Refresh to load the newest models your key can use.">
            <div className="flex gap-1.5">
              <input list={`models-${p.id}`} value={model} onChange={(e) => setModel(e.target.value)} className={inputCls} spellCheck={false} />
              <datalist id={`models-${p.id}`}>{models.map((m) => <option key={m} value={m} />)}</datalist>
              <Button onClick={loadModels} disabled={!p.configured || !!busy} title="Refresh models" icon={busy === 'models' ? <Spinner size={11} /> : <RefreshCw size={13} />} />
            </div>
          </Field>
          <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
            <Button variant="primary" onClick={save} disabled={!!busy}>{busy === 'save' ? <Spinner size={11} /> : null}Save</Button>
            <Button onClick={test} disabled={!!busy || (!p.configured && !key)}>{busy === 'test' ? <Spinner size={11} /> : null}Test connection</Button>
            {!active && p.configured && <Button onClick={() => useModel(p.id, model)} icon={<Zap size={13} />}>Use this model</Button>}
            {p.hasKey && p.keySource === 'settings' && <Button variant="danger" onClick={remove}>Remove key</Button>}
            {result && <span className={clsx('text-[12px]', result.ok ? 'text-green' : 'text-red')}>{result.text}</span>}
          </div>
        </div>
      )}
    </div>
  );
}

const inputCls = 'h-7 w-full rounded-md border border-line-2 bg-bg-3 px-2.5 text-[12.5px] outline-none transition-colors focus:border-accent placeholder:text-fg-3 select-text';

function Field({ label, hint, children }: { label: string; hint?: React.ReactNode; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[12px] font-medium text-fg-2">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11.5px] text-fg-3">{hint}</span>}
    </label>
  );
}

// ---------------- Local AI & GPU ----------------

function LocalSection() {
  const hardware = useStore((s) => s.hardware);
  const [loading, setLoading] = useState(!hardware);
  useEffect(() => { void refreshHardware().finally(() => setLoading(false)); }, []);
  if (loading && !hardware) return <div className="flex items-center gap-2 text-fg-3"><Spinner /> Detecting GPU and memory…</div>;
  if (!hardware) return null;
  const ollama = hardware.ollama;
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-3 gap-2">
        <AcceleratorStat />
        <Stat icon={HardDrive} label="Memory" value={hardware.apple ? `${hardware.ramGB} GB unified` : `${hardware.ramGB} GB RAM`} sub={`${hardware.freeRamGB} GB free now`} />
        <Stat icon={Cpu} label="CPU" value={hardware.cpu} sub={`${hardware.cores} threads · ${hardware.os}`} />
      </div>

      <OnThisPC />

      <div className="flex items-center gap-3 rounded-lg border border-line px-3 py-2.5">
        <span className={clsx('h-2 w-2 rounded-full', ollama.running ? 'bg-green' : ollama.installed ? 'bg-amber' : 'bg-fg-3')} />
        <div className="flex-1 text-[12.5px]">
          <div className="font-medium">Ollama {ollama.running ? 'is running' : ollama.installed ? 'is installed but not running' : 'is not installed'}</div>
          <div className="text-fg-3">
            {ollama.running ? `${ollama.models.length} model(s) downloaded${ollama.models.length ? `: ${ollama.models.slice(0, 4).join(', ')}` : ''}`
              : 'Ollama runs open models locally, using your GPU automatically.'}
          </div>
        </div>
        {!ollama.installed && <Button variant="primary" icon={<Download size={13} />} onClick={() => void openSetup()}>Install Ollama</Button>}
        <Button onClick={() => { setLoading(true); void refreshHardware(true).finally(() => setLoading(false)); }} icon={loading ? <Spinner size={11} /> : <RefreshCw size={13} />}>Re-check</Button>
      </div>

      <ModelMemory />

      <div>
        <div className="mb-1.5 flex items-baseline justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-3">Recommended for this PC</span>
          <span className="text-[11px] text-fg-3">4-bit sizes · fits = weights + context cache in free VRAM</span>
        </div>
        <div className="divide-y divide-line overflow-hidden rounded-lg border border-line">
          {hardware.recommendations.map((r) => <RecRow key={r.model} r={r} installed={ollama.models.some((m) => m.startsWith(r.model))} running={ollama.running} />)}
        </div>
      </div>
      <p className="text-[11.5px] text-fg-3">
        Local models are free and private but less capable than large cloud models. A good setup: a local model for everyday checks,
        and a cloud model (Claude, GPT, Gemini…) with your own key for hard bugs.
      </p>
    </div>
  );
}

/** Letting go of GPU/RAM: models Wolf Code loaded are unloaded on exit, and idle ones are asked about. */
function ModelMemory() {
  const s = useStore((st) => st.settings);
  if (!s) return null;
  const set = (changes: Record<string, unknown>) => void saveSettings(changes, false);
  return (
    <div className="space-y-4 rounded-lg border border-line px-3 py-3">
      <Row title="Unload models when Wolf Code closes"
        desc="Frees the GPU and memory used by the models Wolf Code loaded, and stops an Ollama or LM Studio server that Wolf Code started. Models other apps loaded are left alone.">
        <Toggle checked={s.unload_on_exit ?? true} onChange={(v) => set({ unload_on_exit: v })} label="Unload models when Wolf Code closes" />
      </Row>
      <Row title="Ask about idle models"
        desc="When a model Wolf Code loaded stays in memory unused, ask whether to unload it.">
        <select value={s.idle_minutes ?? 10} onChange={(e) => set({ idle_minutes: Number(e.target.value) })}
          aria-label="Ask about idle models after"
          className="h-7 w-40 rounded-md border border-line-2 bg-bg-3 px-2 text-[12.5px] outline-none focus:border-accent">
          {[5, 10, 30, 60].map((m) => <option key={m} value={m}>After {m} minutes</option>)}
          <option value={0}>Never</option>
        </select>
      </Row>
    </div>
  );
}

/** What runs local models: an Apple chip (unified memory), the GPU(s) with pooled VRAM, or the CPU. */
function AcceleratorStat() {
  const hw = useStore((s) => s.hardware)!;
  const acc = hw.accelerator;
  if (!acc) {
    return <Stat icon={Zap} label="GPU" value={hw.bestGpu || 'No dedicated GPU'} sub={hw.bestGpu ? `${hw.vramGB} GB VRAM` : 'Models run on the CPU'} />;
  }
  const bw = acc.bandwidthGBs ? ` · ${acc.bandwidthGBs} GB/s` : '';
  if (acc.kind === 'apple') {
    return <Stat icon={Cpu} label="Chip" value={acc.name} sub={`${acc.memoryGB} GB unified · GPU can use ${acc.usableGB} GB${bw}`} />;
  }
  if (acc.kind === 'cpu') return <Stat icon={Cpu} label="GPU" value="No GPU for models" sub="Models run on the CPU, from RAM" />;
  const g = hw.gpus.find((x) => !x.integrated && x.vendor === acc.vendor);
  return <Stat icon={Zap} label={acc.count > 1 ? `${acc.count} GPUs` : 'GPU'} value={acc.name}
    sub={`${acc.memoryGB} GB VRAM${acc.count > 1 ? ' total' : ''} · ${g?.accel ?? ''}${bw}`} />;
}

function Stat({ icon: Icon, label, value, sub }: { icon: typeof Cpu; label: string; value: string; sub: string }) {
  return (
    <div className="rounded-lg border border-line px-3 py-2.5">
      <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-3"><Icon size={12} />{label}</div>
      <div className="truncate text-[13px] font-medium" title={value}>{value}</div>
      <div className="truncate text-[11.5px] text-fg-3">{sub}</div>
    </div>
  );
}

function FitBadge({ fit, speed }: { fit: Recommendation['fit'] | ''; speed?: string }) {
  if (!fit) return null;
  return {
    gpu: <Badge tone="green">Fits on GPU · fast</Badge>,
    split: <Badge tone="amber">GPU + RAM · medium</Badge>,
    // On a PC without a GPU, small and mixture-of-experts models still run at a usable speed.
    cpu: speed === 'medium' ? <Badge tone="amber">CPU · usable</Badge> : <Badge tone="muted">Mostly CPU · slow</Badge>,
    'too-big': <Badge tone="red">Too big for this PC</Badge>,
  }[fit];
}

const NO_DIRS: string[] = []; // stable value: a new [] in a store selector re-renders forever

/** Models already on this PC, from any app, and what it takes to use each one. */
function OnThisPC() {
  const scan = useStore((s) => s.localScan);
  const scanning = useStore((s) => s.scanning);
  const userDirs = useStore((s) => s.settings?.model_dirs ?? NO_DIRS);
  useEffect(() => { void refreshLocalModels(); }, []);
  const ready = scan?.models.filter((m) => m.status === 'ready').length ?? 0;

  return (
    <div>
      <div className="mb-1.5 flex items-center gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-3">Models on this PC</span>
        {scan && (
          <span className="text-[11px] text-fg-3">
            {plural(scan.models.length, 'model')}{ready ? ` · ${ready} ready` : ''} · {scan.deep ? 'whole PC' : 'common folders'} searched in {scan.seconds}s{scan.partial ? ' (stopped early)' : ''}
          </span>
        )}
        <span className="flex-1" />
        <Button size="sm" icon={<FolderPlus size={12} />} onClick={() => void addModelFolder()} disabled={!!scanning}>Add folder</Button>
        <Button size="sm" icon={scanning === 'deep' ? <Spinner size={11} /> : <ScanSearch size={12} />} onClick={() => void refreshLocalModels(true)} disabled={!!scanning}
          title="Search every drive for .gguf models and Ollama folders. Can take a minute or two.">
          {scanning === 'deep' ? 'Scanning PC…' : 'Scan whole PC'}
        </Button>
        <Button size="sm" icon={scanning === 'quick' ? <Spinner size={11} /> : <RefreshCw size={12} />} onClick={() => void refreshLocalModels()} disabled={!!scanning} title="Scan again" />
      </div>

      <div className="divide-y divide-line overflow-hidden rounded-lg border border-line">
        {!scan && <div className="flex items-center gap-2 px-3 py-3 text-[12.5px] text-fg-3"><Spinner /> Looking for models from Ollama, LM Studio, Jan, GPT4All, Hugging Face…</div>}
        {scan && scan.models.length === 0 && (
          <div className="px-3 py-3 text-[12.5px] text-fg-3">
            No local models found in the usual places. Download one below, add a folder where you keep models, or scan the whole PC.
          </div>
        )}
        {scan?.models.map((m) => <LocalModelRow key={m.key} m={m} />)}
      </div>

      {scan && (scan.servers.length > 0 || userDirs.length > 0) && (
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] text-fg-3">
          {scan.servers.length > 0 && (
            <span className="flex items-center gap-1.5">
              <span className="h-1.5 w-1.5 rounded-full bg-green" />
              Running: {scan.servers.map((s) => `${s.name} :${s.port} (${plural(s.count, 'model')})`).join(', ')}
            </span>
          )}
          {userDirs.map((d) => (
            <span key={d} className="flex items-center gap-1 rounded bg-bg-3 py-0.5 pl-2 pr-1 font-mono text-[11px]">
              {d}
              <button className="rounded p-0.5 hover:bg-bg-4 hover:text-fg" title="Stop searching this folder" onClick={() => void removeModelFolder(d)}><X size={11} /></button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function LocalModelRow({ m }: { m: LocalModel }) {
  const status = useStore((s) => s.status);
  const [busy, setBusy] = useState(false);
  const active = status?.local && status.model === m.model && m.status === 'ready';
  const meta = [m.sourceName, m.params, m.quant, m.sizeGB ? `${m.sizeGB} GB` : '', m.contextLength ? `${Math.round(m.contextLength / 1024)}K context` : '']
    .filter(Boolean).join(' · ');
  const run = async () => { setBusy(true); try { await useLocalModel(m); } finally { setBusy(false); } };

  let action: React.ReactNode;
  if (active) action = <Badge tone="accent"><Check size={10} />In use</Badge>;
  else if (m.status === 'ready') action = <Button size="sm" variant="primary" onClick={run} disabled={busy}>{busy ? <Spinner size={11} /> : null}Use</Button>;
  else if (m.status === 'start') {
    action = <Button size="sm" variant="primary" onClick={run} disabled={busy} icon={busy ? <Spinner size={11} /> : <Play size={12} />}>
      Start {m.provider === 'lmstudio' ? 'LM Studio' : 'Ollama'} & use
    </Button>;
  } else if (m.status === 'import') {
    action = <Button size="sm" onClick={run} disabled={busy} icon={busy ? <Spinner size={11} /> : <Plus size={12} />}
      title={`Registers this model with Ollama so Wolf Code can run it. Ollama keeps its own copy (about ${m.sizeGB} GB of disk).`}>
      {busy ? 'Adding…' : 'Add to Ollama & use'}
    </Button>;
  } else if (m.status === 'needs-runtime') {
    action = <Button size="sm" icon={<Download size={12} />} onClick={() => void openSetup()} title="Ollama runs this model file. Install it, then scan again.">
      Install Ollama to run
    </Button>;
  } else action = <span className="text-[11.5px] text-fg-3" title="This file is in OneDrive but not downloaded to this PC.">Online-only file</span>;

  return (
    <div className={clsx('flex items-center gap-3 px-3 py-2', m.fit === 'too-big' && 'opacity-60')}>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate font-mono text-[12.5px]" title={m.detail || m.name}>{m.name}</span>
          {m.moe && <Badge tone="muted">MoE</Badge>}
        </div>
        <div className="truncate text-[11.5px] text-fg-3" title={m.path || m.baseUrl}>
          {meta}{m.path && m.format !== 'ollama' ? ` · ${m.path}` : ''}
        </div>
      </div>
      <FitBadge fit={m.fit} />
      {action}
    </div>
  );
}

function RecRow({ r, installed, running }: { r: Recommendation; installed: boolean; running: boolean }) {
  const fit = <FitBadge fit={r.fit} speed={r.speed} />;
  const cmd = `ollama pull ${r.model}`;
  const job = useStore((s) => s.setupJob);
  const busy = !!job && !job.finished;
  if (busy && job.kind === 'pull' && job.model === r.model) {
    const pct = job.total ? Math.round((job.done / job.total) * 100) : 0;
    return (
      <div className="flex items-center gap-3 px-3 py-2">
        <span className="font-mono text-[12.5px]">{r.model}</span>
        <div className="h-1 flex-1 overflow-hidden rounded-full bg-bg-3">
          {job.total ? <div className="h-full rounded-full bg-accent transition-all duration-500" style={{ width: `${pct}%` }} /> : <div className="progress-indeterminate h-full" />}
        </div>
        <span className="w-28 text-right text-[11.5px] tabular-nums text-fg-3">
          {job.phase === 'downloading' ? `${pct}% of ${(job.total / 1e9).toFixed(1)} GB` : job.detail || 'Starting…'}
        </span>
        <Button size="sm" variant="ghost" onClick={() => void cancelSetupJob()}>Cancel</Button>
      </div>
    );
  }
  return (
    <div className={clsx('flex items-center gap-3 px-3 py-2', r.fit === 'too-big' && 'opacity-50')}>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="font-mono text-[12.5px]">{r.model}</span>
          {r.pick === 'fast' && <Badge tone="accent">Best fast pick</Badge>}
          {r.pick === 'quality' && <Badge tone="accent">Best quality pick</Badge>}
          {installed && <Badge tone="green"><Check size={10} />Downloaded</Badge>}
        </div>
        <div className="text-[11.5px] text-fg-3">
          {r.note} · {r.sizeGB} GB{r.maxTokS ? ` · up to ~${r.maxTokS} tok/s here` : ''}
        </div>
      </div>
      {fit}
      {r.fit !== 'too-big' && (installed && running ? (
        <Button size="sm" variant="primary" onClick={() => useModel('ollama', r.model)}>Use</Button>
      ) : running ? (
        <Button size="sm" icon={<Download size={12} />} disabled={busy} onClick={() => void pullModel(r.model)}
          title={busy ? 'Another download is running' : `Download ${r.model} (${r.sizeGB} GB) with Ollama, then use it`}>
          Download
        </Button>
      ) : (
        <Button size="sm" title={`Copy: ${cmd}`} icon={<Copy size={12} />} onClick={() => { void navigator.clipboard?.writeText(cmd); toast(`Copied "${cmd}". Run it in a terminal.`, 'success'); }}>
          Pull command
        </Button>
      ))}
    </div>
  );
}

// ---------------- Analysis ----------------

function AnalysisSection() {
  const s = useStore((st) => st.settings);
  if (!s) return null;
  const set = (changes: Record<string, unknown>) => void saveSettings(changes, false);
  return (
    <div className="space-y-5">
      <Row title="What to check" desc="Kinds of problems the agent looks for.">
        <div className="flex flex-wrap gap-1.5">
          {(['bugs', 'security', 'performance', 'style'] as const).map((k) => (
            <button key={k} onClick={() => {
              const checks = { ...s.checks, [k]: !s.checks[k] };
              if (!Object.values(checks).some(Boolean)) return toast('Keep at least one check on', 'warning');
              set({ checks });
            }}
              className={clsx('h-7 rounded-md border px-3 text-[12.5px] capitalize', s.checks[k] ? 'border-accent/50 bg-accent-soft text-fg' : 'border-line-2 text-fg-3 hover:text-fg-2')}>
              {k}
            </button>
          ))}
        </div>
      </Row>
      <Row title={`Temperature · ${s.temperature}`} desc="Lower gives more consistent, conservative fixes. Ignored by models that don't support it.">
        <input type="range" min={0} max={1} step={0.05} value={s.temperature} onChange={(e) => set({ temperature: Number(e.target.value) })} className="w-56 accent-[var(--accent)]" />
      </Row>
      <Row title={`Requests at once · ${s.concurrency}`} desc="Cloud models review this many files or parts in parallel (rate limits are retried). Local models use only as many as fit in GPU memory, each needs its own cache.">
        <input type="range" min={1} max={16} step={1} value={s.concurrency} onChange={(e) => set({ concurrency: Number(e.target.value) })} className="w-56 accent-[var(--accent)]" />
      </Row>
      <Row title="Context window (local models)" desc="Automatic uses what the model supports and what fits in GPU memory next to its weights. Set a size to override.">
        <select value={s.context_tokens ?? 0} onChange={(e) => set({ context_tokens: Number(e.target.value) })}
          className="h-7 w-56 rounded-md border border-line-2 bg-bg-3 px-2 text-[12.5px] outline-none focus:border-accent">
          <option value={0}>Automatic</option>
          {[8192, 16384, 32768, 65536, 131072, 262144, 1048576].map((t) => (
            <option key={t} value={t}>{t >= 1048576 ? `${t / 1048576}M` : `${t / 1024}K`} tokens</option>
          ))}
        </select>
      </Row>
      <Row title="Skip unchanged files" desc="Reuse the last result when a file hasn't changed since it was analyzed.">
        <div className="flex items-center gap-3">
          <Toggle checked={s.skip_unchanged} onChange={(v) => set({ skip_unchanged: v })} label="Skip unchanged files" />
          <button className="text-[12px] text-accent hover:underline" onClick={async () => { await bridge.clearCache(); toast('Saved results cleared', 'success'); }}>Clear saved results</button>
        </div>
      </Row>
      <Row title="Analyze only, never write" desc="Fixes are shown for review but can't be applied to your files.">
        <Toggle checked={s.analyze_only} onChange={(v) => set({ analyze_only: v })} label="Analyze only" />
      </Row>
      <TestFolders folders={s.test_folders ?? {}} />
    </div>
  );
}

function TestFolders({ folders }: { folders: Record<string, TestChoice> }) {
  const entries = Object.entries(folders).sort(([a], [b]) => a.localeCompare(b));
  return (
    <div className="border-b border-line pb-4 last:border-0">
      <div className="text-[13px] font-medium">Running project tests</div>
      <div className="text-[12px] text-fg-3">
        Running a project's tests runs its code and the model's fixes on this computer. Wolf Code asks the first time you
        debug a folder with tests; your answers are listed here.
      </div>
      {entries.length === 0 ? (
        <div className="mt-2 text-[12px] text-fg-3">No folders yet.</div>
      ) : (
        <div className="mt-2 space-y-1">
          {entries.map(([folder, choice]) => (
            <div key={folder} className="flex items-center gap-2 rounded-md border border-line px-2.5 py-1.5">
              <span className="min-w-0 flex-1 truncate font-mono text-[11.5px]" title={folder}>{folder}</span>
              <select value={choice} onChange={(e) => void setTestPermission(folder, e.target.value as TestChoice)}
                aria-label={`Tests in ${folder}`}
                className="h-6 rounded-md border border-line-2 bg-bg-3 px-1.5 text-[12px] outline-none focus:border-accent">
                <option value="run">Run tests</option>
                <option value="check">Check without running</option>
              </select>
              <button className="text-[12px] text-accent hover:underline" onClick={() => void setTestPermission(folder, '')}
                title="Ask again the next time this folder is debugged">Forget</button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Row({ title, desc, children }: { title: string; desc: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-6 border-b border-line pb-4 last:border-0">
      <div className="min-w-0">
        <div className="text-[13px] font-medium">{title}</div>
        <div className="text-[12px] text-fg-3">{desc}</div>
      </div>
      <div className="shrink-0 pt-0.5">{children}</div>
    </div>
  );
}

// ---------------- Appearance ----------------

function AppearanceSection() {
  const theme = useStore((s) => s.settings?.theme ?? 'system');
  const options: { id: Theme; label: string; icon: typeof Sun }[] = [
    { id: 'system', label: 'Match system', icon: Monitor },
    { id: 'dark', label: 'Dark', icon: Moon },
    { id: 'light', label: 'Light', icon: Sun },
  ];
  return (
    <div className="space-y-3">
      <div className="text-[13px] font-medium">Theme</div>
      <div className="grid grid-cols-3 gap-2">
        {options.map((o) => (
          <button key={o.id} onClick={() => setTheme(o.id)}
            className={clsx('overflow-hidden rounded-lg border text-left', theme === o.id ? 'border-accent ring-1 ring-accent' : 'border-line-2 hover:border-fg-3')}>
            <ThemePreview kind={o.id} />
            <div className="flex items-center gap-1.5 px-2.5 py-2 text-[12.5px]"><o.icon size={13} />{o.label}</div>
          </button>
        ))}
      </div>
    </div>
  );
}

function ThemePreview({ kind }: { kind: Theme }) {
  const half = (dark: boolean) => (
    <div className={clsx('flex h-full flex-1', dark ? 'bg-[#0b0c10]' : 'bg-white')}>
      <div className={clsx('w-3', dark ? 'bg-[#0f1015]' : 'bg-[#f7f7f9]')} />
      <div className="flex-1 space-y-1 p-1.5">
        <div className={clsx('h-1 w-3/4 rounded', dark ? 'bg-[#2a2e39]' : 'bg-[#d5d7de]')} />
        <div className="h-1 w-1/2 rounded bg-[#7a6ff0]" />
        <div className={clsx('h-1 w-2/3 rounded', dark ? 'bg-[#2a2e39]' : 'bg-[#d5d7de]')} />
      </div>
    </div>
  );
  return <div className="flex h-16 border-b border-line">{kind === 'system' ? <>{half(true)}{half(false)}</> : half(kind === 'dark')}</div>;
}
