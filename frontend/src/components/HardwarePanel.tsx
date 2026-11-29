import { useEffect, useRef, useState } from 'react';
import clsx from 'clsx';
import { Apple, Cpu, MemoryStick, Settings2, Zap } from 'lucide-react';
import { bridge, isMock } from '../lib/bridge';
import type { Gpu, Hardware, HardwareLive, ModelProfile } from '../lib/types';
import { toggle, useStore } from '../store';
import { Badge, Spinner } from './ui';

const HISTORY = 60; // samples kept for the load graph (one per second)

/** Status bar item: what runs the models here, e.g. "RTX 4090 · 24 GB" or "M4 Pro · 48 GB unified". Click for live details. */
export function HardwareButton({ className }: { className: string }) {
  const hardware = useStore((s) => s.hardware);
  // ?mock&panel=hardware opens it (browser mock only: screenshots and the UI smoke test)
  const [open, setOpen] = useState(() => isMock && new URLSearchParams(location.search).get('panel') === 'hardware');
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('mousedown', close);
    window.addEventListener('keydown', key);
    return () => { window.removeEventListener('mousedown', close); window.removeEventListener('keydown', key); };
  }, [open]);

  if (!hardware) return null;
  const acc = hardware.accelerator;
  const label = statusLabel(hardware);
  return (
    <div className="relative flex" ref={ref}>
      <button className={clsx(className, open && 'bg-bg-4 text-fg')} onClick={() => setOpen(!open)} title={acc?.label ?? hardware.bestGpu}>
        {acc?.kind === 'apple' ? <Apple size={12} /> : acc?.kind === 'cpu' ? <Cpu size={12} /> : <Zap size={12} />}
        {label}
      </button>
      {open && <HardwarePanel hardware={hardware} />}
    </div>
  );
}

function statusLabel(hw: Hardware) {
  const acc = hw.accelerator;
  if (!acc) return hw.bestGpu ? `${hw.bestGpu.replace(/^NVIDIA GeForce /, '')} · ${hw.vramGB} GB` : `CPU · ${hw.ramGB} GB`;
  if (acc.kind === 'apple') return `${hw.apple?.chipShort ?? acc.name.replace(/^Apple /, '')} · ${acc.memoryGB} GB unified`;
  if (acc.kind === 'cpu') return `CPU only · ${Math.round(hw.ramGB)} GB RAM`;
  return acc.label;
}

function useLive(ms = 1000) {
  const [live, setLive] = useState<HardwareLive | null>(null);
  const [history, setHistory] = useState<Record<string, number[]>>({});
  useEffect(() => {
    let alive = true;
    let timer = 0;
    const tick = async () => {
      try {
        const l = await bridge.hardwareLive();
        if (!alive) return;
        setLive(l);
        setHistory((h) => {
          const next = { ...h };
          for (const g of l.gpus) {
            if (g.utilPct == null) continue;
            const id = g.id ?? String(g.index ?? 0);
            next[id] = [...(h[id] ?? []), g.utilPct].slice(-HISTORY);
          }
          if (l.cpuPct != null) next.cpu = [...(h.cpu ?? []), l.cpuPct].slice(-HISTORY);
          return next;
        });
      } catch { /* bridge busy: try again next tick */ }
      if (alive) timer = window.setTimeout(tick, ms);
    };
    void tick();
    return () => { alive = false; clearTimeout(timer); };
  }, [ms]);
  return { live, history };
}

function HardwarePanel({ hardware }: { hardware: Hardware }) {
  const { live, history } = useLive();
  const [profile, setProfile] = useState<ModelProfile | null>(null);
  const status = useStore((s) => s.status);
  useEffect(() => { void bridge.modelProfile().then(setProfile).catch(() => setProfile(null)); }, [status?.model, status?.provider]);

  const acc = hardware.accelerator;
  const groupVendor = acc?.kind === 'gpu' ? acc.vendor : undefined;
  const main = hardware.gpus.filter((g) => !g.integrated && (!groupVendor || g.vendor === groupVendor));
  const others = hardware.gpus.filter((g) => !main.includes(g));
  const liveFor = (g: Gpu) => live?.gpus.find((l) => (l.id ?? '') === (g.id ?? '') || (l.index === g.index && l.vendor === g.vendor));

  return (
    <div className="rise absolute bg-bg-2 bottom-[26px] right-0 z-[70] max-h-[min(640px,78vh)] w-[400px] overflow-y-auto rounded-lg border border-line-2 text-[12px] text-fg shadow-pop"
      onMouseDown={(e) => e.stopPropagation()}>
      <div className="border-b border-line px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <span className="text-[13.5px] font-semibold">{acc?.kind === 'apple' ? hardware.apple?.chip ?? acc.name : acc?.name ?? hardware.bestGpu}</span>
          {acc && acc.kind !== 'cpu' && <Badge tone="accent">{acc.memoryGB} GB {acc.memoryKind}</Badge>}
          <span className="flex-1" />
          {!live && <Spinner size={11} />}
        </div>
        <div className="mt-0.5 text-[11.5px] text-fg-3">{subtitle(hardware)}</div>
      </div>

      {acc?.kind === 'apple' && hardware.apple && <AppleCard hw={hardware} live={live} history={history['Apple-0'] ?? []} />}
      {acc?.kind !== 'apple' && main.map((g) => (
        <GpuCard key={g.id ?? g.name} g={{ ...g, ...stripNulls(liveFor(g)) }} history={history[g.id ?? ''] ?? []} />
      ))}
      {acc?.kind === 'cpu' && (
        <div className="px-3.5 py-2.5 text-fg-2">
          No GPU that local models can use was found, so they run on the CPU from system RAM. That works for small models (1-4B) at a few tokens per second.
        </div>
      )}

      <Section title="System">
        <Meter label="CPU" pct={live?.cpuPct ?? null} right={live?.cpuPct != null ? `${live.cpuPct}%` : '…'} history={history.cpu} />
        <div className="truncate text-[11.5px] text-fg-3" title={hardware.cpu}>{hardware.cpu} · {hardware.cores} threads</div>
        <Meter label="RAM" pct={live ? 100 * (1 - live.freeRamGB / Math.max(1, live.ramGB)) : null}
          right={live ? `${(live.ramGB - live.freeRamGB).toFixed(1)} / ${live.ramGB} GB` : '…'} />
        {others.length > 0 && (
          <div className="text-[11.5px] text-fg-3">
            Also: {others.map((g) => `${g.shortName ?? g.name}${g.integrated ? ' (integrated, not used for models)' : ''}`).join(', ')}
          </div>
        )}
      </Section>

      <Section title="Loaded in Ollama">
        {!live ? <div className="text-fg-3">…</div> : live.ollama.length === 0 ? (
          <div className="text-fg-3">No model in memory. The first request loads it.</div>
        ) : live.ollama.map((m) => {
          const bw = acc?.bandwidthGBs;
          return (
            <div key={m.name} className="rounded-md border border-line px-2.5 py-1.5">
              <div className="flex items-center gap-2">
                <span className="truncate font-medium">{m.name}</span>
                <span className="text-[11px] text-fg-3">{[m.params, m.quant].filter(Boolean).join(' · ')}</span>
                <span className="flex-1" />
                <Badge tone={m.gpuPct >= 100 ? 'green' : m.gpuPct > 0 ? 'amber' : 'muted'}>
                  {m.gpuPct >= 100 ? '100% GPU' : m.gpuPct > 0 ? `${m.gpuPct}% GPU / ${100 - m.gpuPct}% CPU` : 'CPU'}
                </Badge>
              </div>
              <div className="mt-0.5 text-[11.5px] text-fg-3">
                {m.sizeGB} GB in memory{m.context ? ` · ${fmtTokens(m.context)} context` : ''}
                {bw && m.gpuPct >= 100 ? ` · up to ~${Math.round(bw / m.sizeGB)} tok/s (bandwidth ÷ size)` : ''}
              </div>
            </div>
          );
        })}
      </Section>

      {profile && !profile.error && (
        <Section title="Active model">
          <div className="flex items-center gap-2">
            <span className="truncate font-medium">{profile.model}</span>
            <Badge tone="muted">{profile.tier === 'cloud' ? 'Cloud' : profile.tier === 'small' ? 'Small model' : 'Large model'}</Badge>
          </div>
          <Specs rows={[
            ['Context window', `${fmtTokens(profile.context)} tokens`],
            ['Code per request', `${(profile.chunkChars / 1000).toFixed(0)}K characters`],
            ['Requests at once', String(profile.parallel)],
            ['Reply format', profile.replyFormat === 'code_block' ? 'Code block' : 'JSON'],
            profile.paramsB ? ['Parameters', `${profile.paramsB}B${profile.moe ? ' (mixture of experts)' : ''}`] : null,
            profile.sizeGB ? ['Weights', `${profile.sizeGB} GB${profile.quant ? ` · ${profile.quant}` : ''}`] : null,
          ]} />
          {profile.notes.map((n) => <div key={n} className="text-[11.5px] text-fg-3">{n}</div>)}
        </Section>
      )}

      <button onClick={() => toggle.settings('local')} className="flex w-full items-center gap-1.5 border-t border-line px-3.5 py-2 text-left text-[12px] text-fg-2 hover:bg-bg-3 hover:text-fg">
        <Settings2 size={13} /> Local models and recommendations for this machine
      </button>
    </div>
  );
}

function subtitle(hw: Hardware) {
  const acc = hw.accelerator;
  if (acc?.kind === 'apple') {
    const a = hw.apple;
    return ['Apple silicon · Metal', a?.gpuCores ? `${a.gpuCores}-core GPU` : '',
      a?.perfCores ? `${a.perfCores}P${a.effCores ? ` + ${a.effCores}E` : ''} CPU cores` : '', hw.os].filter(Boolean).join(' · ');
  }
  if (acc?.kind === 'cpu') return `${hw.cpu} · ${hw.os}`;
  const g = hw.gpus.find((x) => !x.integrated && x.vendor === acc?.vendor);
  return [acc?.vendor, g?.arch, g?.accel, g?.cuda ? `CUDA ${g.cuda}` : '', g?.driver ? `driver ${g.driver}` : '',
    acc && acc.count > 1 ? `${acc.count} GPUs, memory pooled for models` : ''].filter(Boolean).join(' · ');
}

function GpuCard({ g, history }: { g: Gpu; history: number[] }) {
  const usedMB = g.usedMB ?? (g.vramMB - g.freeMB);
  const rate = g.memClockMaxMHz ? `${((g.memClockMaxMHz * 2) / 1000).toFixed(0)} Gbps` : '';
  return (
    <Section title={g.shortName ?? g.name} right={[g.pstate, g.tempC != null ? `${g.tempC}°C` : ''].filter(Boolean).join(' · ')}>
      {g.live !== false ? (
        <>
          <Meter label="GPU load" pct={g.utilPct ?? null} right={g.utilPct != null ? `${g.utilPct}%` : '—'} history={history} />
          <Meter label="VRAM" pct={g.vramMB ? (100 * usedMB) / g.vramMB : null} right={`${gb(usedMB)} / ${gb(g.vramMB)} GB`} />
        </>
      ) : (
        <div className="text-[11.5px] text-fg-3">{gb(g.vramMB)} GB · live usage isn't available for this GPU's driver</div>
      )}
      <Specs rows={[
        g.bandwidthGBs ? ['Memory bandwidth', `${g.bandwidthGBs} GB/s`] : null,
        g.busWidth ? ['Memory bus', `${g.busWidth}-bit${rate ? ` · ${rate}` : ''}`] : null,
        g.memClockMaxMHz ? ['Memory clock', `${num(g.memClockMHz)} / ${num(g.memClockMaxMHz)} MHz`] : null,
        g.smClockMaxMHz ? ['Core clock', `${num(g.smClockMHz)} / ${num(g.smClockMaxMHz)} MHz`] : null,
        g.cores ? [g.vendor === 'NVIDIA' ? 'CUDA cores' : 'Cores', num(g.cores)] : null,
        g.computeCap ? ['Compute capability', `${g.computeCap}${g.arch ? ` · ${g.arch}` : ''}`] : null,
        g.powerW != null || g.powerLimitW ? ['Power', `${g.powerW != null ? Math.round(g.powerW) : '—'} / ${g.powerLimitW != null ? Math.round(g.powerLimitW) : '—'} W`] : null,
        g.fanPct != null ? ['Fan', `${g.fanPct}%`] : null,
        g.pcieGen ? ['PCIe link', `Gen${g.pcieGen} x${g.pcieWidth}${g.pcieGenMax ? ` (max Gen${g.pcieGenMax} x${g.pcieWidthMax})` : ''}`] : null,
        g.memUtilPct != null ? ['Memory controller', `${g.memUtilPct}% busy`] : null,
      ]} />
    </Section>
  );
}

function AppleCard({ hw, live, history }: { hw: Hardware; live: HardwareLive | null; history: number[] }) {
  const a = hw.apple!;
  const l = live?.gpus[0];
  return (
    <Section title="Unified memory">
      <Meter label="GPU load" pct={l?.utilPct ?? null} right={l?.utilPct != null ? `${l.utilPct}%` : '—'} history={history} />
      {l?.usedMB != null && <Meter label="GPU memory" pct={(100 * l.usedMB) / (a.gpuUsableGB * 1024)} right={`${gb(l.usedMB)} / ${a.gpuUsableGB} GB`} />}
      <Specs rows={[
        ['Unified memory', `${a.unifiedGB} GB`],
        ['GPU can use', `${a.gpuUsableGB} GB${a.wiredLimitSet ? ' (custom limit)' : ' (macOS default)'}`],
        a.bandwidthGBs ? ['Memory bandwidth', `${a.bandwidthGBs} GB/s`] : null,
        a.gpuCores ? ['GPU cores', String(a.gpuCores)] : null,
        a.perfCores ? ['CPU cores', `${a.perfCores} performance${a.effCores ? ` + ${a.effCores} efficiency` : ''}`] : null,
      ]} />
      {!a.wiredLimitSet && (
        <div className="text-[11.5px] text-fg-3">
          To give the GPU more memory for bigger models: <code className="selectable rounded bg-bg-3 px-1">sudo sysctl iogpu.wired_limit_mb={Math.round(a.unifiedGB * 1024 * 0.85)}</code> (until restart)
        </div>
      )}
    </Section>
  );
}

function Section({ title, right, children }: { title: string; right?: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5 border-b border-line px-3.5 py-2.5 last:border-0">
      <div className="flex items-center text-[10.5px] font-semibold uppercase tracking-[0.06em] text-fg-3">
        <span className="flex items-center gap-1.5">{title === 'System' ? <MemoryStick size={11} /> : null}{title}</span>
        <span className="flex-1" />
        {right && <span className="normal-case tracking-normal">{right}</span>}
      </div>
      {children}
    </div>
  );
}

function Meter({ label, pct, right, history }: { label: string; pct: number | null; right: string; history?: number[] }) {
  const p = pct == null ? 0 : Math.max(0, Math.min(100, pct));
  return (
    <div>
      <div className="mb-0.5 flex items-center text-[11.5px]">
        <span className="text-fg-2">{label}</span>
        <span className="flex-1" />
        {history && history.length > 1 && <Spark values={history} />}
        <span className="w-[92px] text-right tabular-nums text-fg">{right}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-bg-4">
        <div className={clsx('h-full rounded-full transition-[width] duration-500', p > 92 ? 'bg-amber' : 'bg-accent')} style={{ width: `${p}%` }} />
      </div>
    </div>
  );
}

function Spark({ values }: { values: number[] }) {
  const w = 90, h = 14;
  const pts = values.map((v, i) => `${(i / (HISTORY - 1)) * w + (w - ((values.length - 1) / (HISTORY - 1)) * w)},${h - (v / 100) * h}`).join(' ');
  return (
    <svg width={w} height={h} className="mr-2 text-accent" aria-hidden>
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth={1.2} strokeLinejoin="round" />
    </svg>
  );
}

function Specs({ rows }: { rows: ([string, string] | null)[] }) {
  const shown = rows.filter((r): r is [string, string] => !!r);
  if (!shown.length) return null;
  return (
    <div className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 pt-0.5 text-[11.5px]">
      {shown.map(([k, v]) => (
        <div key={k} className="contents">
          <span className="text-fg-3">{k}</span>
          <span className="selectable truncate text-right tabular-nums text-fg-2" title={v}>{v}</span>
        </div>
      ))}
    </div>
  );
}

const gb = (mb: number) => (mb / 1024).toFixed(1);
const num = (n: number | null | undefined) => (n == null ? '—' : n.toLocaleString());
const fmtTokens = (t: number) => (t >= 1024 * 1024 ? `${+(t / 1048576).toFixed(1)}M` : t >= 1024 ? `${Math.round(t / 1024)}K` : String(t));

function stripNulls<T extends object>(o: T | undefined): Partial<T> {
  if (!o) return {};
  return Object.fromEntries(Object.entries(o).filter(([, v]) => v != null)) as Partial<T>;
}
