import { create } from 'zustand';
import { bridge } from './lib/bridge';
import type {
  AnalysisResult, ChatTurn, DebugRunStatus, Entry, FileInfo, GitInfo, Hardware, IdleModel, LocalModel, LocalScan,
  ModelLoadStatus, ProviderInfo, Settings, SetupInfo, SetupJob, Status, TestChoice, Theme,
} from './lib/types';
import { basename, escapeHtml, plural } from './lib/util';

export type TabKind = 'welcome' | 'file' | 'diff';
export interface Tab { id: string; kind: TabKind; path?: string }

export type FileStatus = 'running' | 'done' | 'error' | 'applied' | 'rejected';
export interface FileAnalysis {
  path: string;
  status: FileStatus;
  error?: string;
  result?: AnalysisResult;
  selected: number[]; // hunk ids ticked for "Accept selected"
}

export type AgentItem =
  | { id: number; kind: 'user'; text: string; file?: string }
  | { id: number; kind: 'assistant'; text: string }
  | { id: number; kind: 'step'; status: 'running' | 'done' | 'error' | 'info'; title: string; detail?: string; path?: string }
  | { id: number; kind: 'fix'; path: string }
  | { id: number; kind: 'thinking' }
  /** "Run this project's tests?" asked before the first Debug in a folder with tests. */
  | { id: number; kind: 'permission'; folder: string; answer?: TestChoice };

export interface LogLine { time: string; text: string; level: 'info' | 'success' | 'warning' | 'error' }
export interface Toast { id: number; text: string; kind: 'info' | 'success' | 'warning' | 'error' }

export type SettingsSection = 'models' | 'local' | 'analysis' | 'appearance';

interface State {
  ready: boolean;
  version: string;
  settings: Settings | null;
  status: Status | null;
  providers: ProviderInfo[];
  hardware: Hardware | null;
  localScan: LocalScan | null;
  scanning: '' | 'quick' | 'deep';
  resolvedTheme: 'dark' | 'light';

  workspace: { root: string; name: string } | null;
  tree: Record<string, Entry[]>;
  expanded: Record<string, boolean>;
  queue: FileInfo[];
  git: GitInfo | null;
  undoCount: number;
  commitCount: number;

  tabs: Tab[];
  activeTab: string;
  files: Record<string, { content?: string; error?: string }>;
  analyses: Record<string, FileAnalysis>;
  reveal: { path: string; line: number; nonce: number } | null;
  cursor: { line: number; col: number } | null;

  agent: AgentItem[];
  chats: Record<string, ChatTurn[]>;
  running: { done: number; total: number } | null;
  runId: string | null;
  asking: boolean;

  log: LogLine[];
  toasts: Toast[];
  /** Local models Wolf Code loaded that sit unused in memory: the user is asked to unload them. */
  idleModels: IdleModel[];
  /** Local models loading into memory now, and the load that just finished. */
  modelLoad: ModelLoadStatus;
  /** First-launch setup: install Ollama, download a model that fits. */
  setupOpen: boolean;
  setup: SetupInfo | null;
  setupJob: SetupJob | null;

  sidebar: boolean;
  panel: boolean;
  agentPanel: boolean;
  view: 'explorer' | 'scm';
  panelTab: 'problems' | 'output';
  settingsOpen: SettingsSection | null;
  paletteOpen: boolean;
  severityFilter: 'all' | 'high' | 'medium' | 'low';
}

export const useStore = create<State>(() => ({
  ready: false,
  version: '',
  settings: null,
  status: null,
  providers: [],
  hardware: null,
  localScan: null,
  scanning: '',
  resolvedTheme: (document.documentElement.dataset.theme as 'dark' | 'light') || 'dark',

  workspace: null,
  tree: {},
  expanded: {},
  queue: [],
  git: null,
  undoCount: 0,
  commitCount: 0,

  tabs: [{ id: 'welcome', kind: 'welcome' }],
  activeTab: 'welcome',
  files: {},
  analyses: {},
  reveal: null,
  cursor: null,

  agent: [],
  chats: {},
  running: null,
  runId: null,
  asking: false,

  log: [],
  toasts: [],
  idleModels: [],
  modelLoad: { loading: [], last: null },
  setupOpen: false,
  setup: null,
  setupJob: null,

  sidebar: true,
  panel: true,
  agentPanel: true,
  view: 'explorer',
  panelTab: 'problems',
  settingsOpen: null,
  paletteOpen: false,
  severityFilter: 'all',
}));

const set = useStore.setState;
const get = useStore.getState;

let nextId = 1;
const id = () => nextId++;

// ---------------- small helpers ----------------

export function log(text: string, level: LogLine['level'] = 'info') {
  const time = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  set((s) => ({ log: [...s.log.slice(-499), { time, text, level }] }));
}

export function toast(text: string, kind: Toast['kind'] = 'info') {
  const t = { id: id(), text, kind };
  set((s) => ({ toasts: [...s.toasts, t] }));
  setTimeout(() => set((s) => ({ toasts: s.toasts.filter((x) => x.id !== t.id) })), 3800);
}

type NewAgentItem = AgentItem extends infer T ? (T extends AgentItem ? Omit<T, 'id'> & { id?: number } : never) : never;

function pushAgent(item: NewAgentItem): number {
  const full = { ...item, id: item.id ?? id() } as AgentItem;
  set((s) => ({ agent: [...s.agent, full] }));
  return full.id;
}

function updateAgent(itemId: number, patch: Partial<AgentItem>) {
  set((s) => ({ agent: s.agent.map((a) => (a.id === itemId ? ({ ...a, ...patch } as AgentItem) : a)) }));
}

function setAnalysis(path: string, patch: Partial<FileAnalysis>) {
  set((s) => ({
    analyses: { ...s.analyses, [path]: { ...(s.analyses[path] ?? { path, status: 'running', selected: [] }), ...patch } },
  }));
}

// ---------------- theme ----------------

const media = window.matchMedia('(prefers-color-scheme: light)');

export function applyTheme(theme: Theme) {
  const resolved = theme === 'system' ? (media.matches ? 'light' : 'dark') : theme;
  document.documentElement.dataset.theme = resolved;
  try { localStorage.setItem('wolf-theme', theme); } catch { /* storage unavailable */ }
  set({ resolvedTheme: resolved });
}
media.addEventListener('change', () => applyTheme(get().settings?.theme ?? 'system'));

export async function setTheme(theme: Theme) {
  applyTheme(theme);
  await saveSettings({ theme }, false);
}

// ---------------- startup ----------------

export async function boot() {
  const [version, settings] = await Promise.all([bridge.version().catch(() => ''), bridge.settings()]);
  set({ version, settings, ready: true });
  applyTheme(settings.theme);
  void refreshStatus();
  void refreshProviders();
  void refreshUndo();
  void refreshLocalModels(); // quick scan for local models already on this PC (picker + settings)
  void checkSetup();         // no AI engine or model yet: open the setup screen
  // Reopen the last workspace.
  try {
    const last = localStorage.getItem('wolf-workspace');
    if (last) await loadWorkspace(last);
  } catch { /* ignore */ }
  if (new URLSearchParams(location.search).get('mock') === 'demo') await runDemo();
  void checkIdleModels();
  setInterval(() => void checkIdleModels(), 60_000);
  void watchModelLoads();
  document.body.dataset.booted = '1'; // read by the UI smoke test
}

// ---------------- first-launch setup ----------------

/** On start: opens the setup screen if it was never finished and no model can be used yet. */
async function checkSetup() {
  const info = await bridge.setupInfo().catch(() => null);
  if (!info) return;
  set({ setup: info, setupJob: info.job });
  if (info.needed) set({ setupOpen: true });
  if (info.job && !info.job.finished) void watchSetupJob();
}

export async function openSetup() {
  set({ setupOpen: true, settingsOpen: null });
  await refreshSetup();
}

export async function refreshSetup() {
  const info = await bridge.setupInfo().catch(() => null);
  if (info) set({ setup: info, setupJob: info.job ?? get().setupJob });
  return info;
}

/** Closes the setup screen; it won't open on its own again (it stays in the Welcome screen and commands). */
export async function closeSetup() {
  set({ setupOpen: false });
  const settings = await bridge.setupComplete().catch(() => null);
  if (settings) set({ settings });
  void refreshStatus();
  void refreshProviders();
}

export async function installOllama() {
  const res = await bridge.setupInstallOllama().catch((e: unknown) => ({ success: false, error: String(e), job: undefined }));
  if (!res.success || !res.job) { toast(res.error || 'Could not start the installation', 'error'); return; }
  log('Installing Ollama…');
  set({ setupJob: res.job });
  void watchSetupJob();
}

/** Downloads a model with Ollama; when done it becomes the active model. */
export async function pullModel(model: string) {
  const res = await bridge.setupPullModel(model).catch((e: unknown) => ({ success: false, error: String(e), job: undefined }));
  if (!res.success || !res.job) { toast(res.error || 'Could not start the download', 'error'); return; }
  log(`Downloading ${model}…`);
  set({ setupJob: res.job });
  void watchSetupJob();
}

export async function cancelSetupJob() {
  await bridge.setupCancel().catch(() => false);
}

let watchingSetup = false;

async function watchSetupJob() {
  if (watchingSetup) return;
  watchingSetup = true;
  try {
    for (;;) {
      const job = await bridge.setupJob().catch(() => null);
      set({ setupJob: job });
      if (!job || job.finished) {
        if (job) await setupJobFinished(job);
        return;
      }
      await new Promise((r) => setTimeout(r, 500));
    }
  } finally {
    watchingSetup = false;
  }
}

async function setupJobFinished(job: SetupJob) {
  const what = job.kind === 'install' ? `Ollama ${job.version ?? ''}`.trim() : job.model ?? 'the model';
  if (job.ok) {
    log(job.kind === 'install' ? `Installed ${what}` : `Downloaded ${what}: it is now the active model`, 'success');
    toast(job.kind === 'install' ? `${what} is installed and running` : `${what} is downloaded and ready to use`, 'success');
  } else if (job.cancelled) {
    log(job.kind === 'install' ? 'Ollama installation cancelled' : `Download of ${what} cancelled`, 'warning');
  } else {
    log(job.error, 'error');
  }
  await refreshSetup();
  void refreshHardware();
  void refreshLocalModels();
  const settings = await bridge.settings().catch(() => null);
  if (settings) set({ settings });
  void refreshStatus();
  void refreshProviders();
}

// ---------------- local models loading ----------------

let lastLoadLogged = 0;

/** Polls the backend for model loads: often while work runs or a load is shown, rarely otherwise. */
async function watchModelLoads() {
  const status = await bridge.modelLoadStatus().catch(() => null);
  if (status) {
    set({ modelLoad: status });
    const done = status.last;
    if (done) {
      const finishedAt = Date.now() - done.ago * 1000;
      if (Math.abs(finishedAt - lastLoadLogged) > 1500) {
        lastLoadLogged = finishedAt;
        if (done.ok) log(`Loaded ${done.model} in ${done.seconds} s${done.gpuPercent != null ? ` · ${gpuShare(done.gpuPercent)}` : ''}`, 'success');
        else log(`Couldn't load ${done.model}: ${done.error}`, 'error');
      }
    }
  }
  const s = get();
  const busy = !!s.running || s.asking || s.modelLoad.loading.length > 0 || !!s.modelLoad.last;
  setTimeout(() => void watchModelLoads(), busy ? 500 : 2500);
}

/** "100% on GPU", or how the model is split between GPU memory and RAM. */
export function gpuShare(pct: number) {
  if (pct >= 100) return 'all on GPU';
  if (pct <= 0) return 'running from RAM (CPU)';
  return `${pct}% on GPU, the rest in RAM (slower)`;
}

// ---------------- local models left idle ----------------

/** Asks the backend which local models Wolf Code loaded are sitting unused (never while it works). */
export async function checkIdleModels() {
  if (get().running || get().asking) return;
  const idle = await bridge.idleModels().catch(() => [] as IdleModel[]);
  set({ idleModels: idle });
}

export async function unloadIdleModels(ids: string[]) {
  set((s) => ({ idleModels: s.idleModels.filter((m) => !ids.includes(m.id)) }));
  const res = await bridge.unloadModels(ids).catch((e: unknown) => ({ success: false, error: String(e), unloaded: [] }));
  if (res.success) toast(`Unloaded ${(res.unloaded ?? []).join(', ')}: its memory is free again`, 'success');
  else toast(res.error || 'Could not unload the model', 'error');
}

export async function keepIdleModels(ids: string[]) {
  set((s) => ({ idleModels: s.idleModels.filter((m) => !ids.includes(m.id)) }));
  await bridge.keepModels(ids).catch(() => false);
}

export async function refreshStatus() {
  try {
    const status = await bridge.status();
    set({ status });
    if (!status.ready) log(status.message, 'warning');
  } catch (e) {
    log(`Status check failed: ${e}`, 'error');
  }
}

export async function refreshProviders() {
  set({ providers: await bridge.providers() });
}

export async function refreshHardware(force = false) {
  const hardware = await bridge.hardware(force);
  set({ hardware });
  return hardware;
}

export async function refreshUndo() {
  const [u, c] = await Promise.all([bridge.undoStatus(), bridge.gitCommitStatus()]);
  set({ undoCount: u.count, commitCount: c.count });
}

// ---------------- settings ----------------

export async function saveSettings(changes: Record<string, unknown>, announce = true) {
  const res = await bridge.saveSettings(changes);
  if (!res.success || !res.settings) {
    toast(res.error || 'Could not save settings', 'error');
    return false;
  }
  set({ settings: res.settings });
  if (announce) toast('Settings saved', 'success');
  if ('provider' in changes || 'model' in changes || 'api_key' in changes || 'clear_api_key' in changes) {
    await Promise.all([refreshStatus(), refreshProviders()]);
  }
  return true;
}

export async function useModel(providerId: string, model: string, baseUrl?: string) {
  const changes: Record<string, unknown> = { provider: providerId, for_provider: providerId, model };
  if (baseUrl) changes.base_url = baseUrl;
  const ok = await saveSettings(changes, false);
  if (ok) {
    const p = get().providers.find((x) => x.id === providerId);
    toast(`Using ${model}${p ? ` · ${p.name}` : ''}`, 'success');
    log(`Model switched to ${model} (${p?.name ?? providerId})`);
  }
  return ok;
}

// ---------------- local models already on this PC ----------------

export async function refreshLocalModels(deep = false) {
  if (get().scanning) return get().localScan;
  set({ scanning: deep ? 'deep' : 'quick' });
  try {
    const localScan = await bridge.scanLocalModels(deep);
    set({ localScan });
    if (deep) {
      const n = localScan.models.length;
      log(`Scanned the whole PC in ${localScan.seconds}s: ${plural(n, 'local model')} found`, 'success');
      toast(`${plural(n, 'local model')} found on this PC`, n ? 'success' : 'info');
    }
    return localScan;
  } catch (e) {
    toast(`Scan failed: ${e}`, 'error');
    return get().localScan;
  } finally {
    set({ scanning: '' });
  }
}

/** Makes a found model usable (starting its app or registering it with Ollama if needed), then selects it. */
export async function useLocalModel(m: LocalModel): Promise<boolean> {
  let target = m;
  if (m.status === 'start') {
    const name = m.provider === 'lmstudio' ? 'lmstudio' : 'ollama';
    toast(`Starting ${name === 'ollama' ? 'Ollama' : 'LM Studio'}…`, 'info');
    const res = await bridge.startLocalRuntime(name);
    if (!res.success) { toast(res.error ?? 'Could not start it', 'error'); return false; }
    const scan = await refreshLocalModels();
    const again = scan?.models.find((x) => x.key === m.key || (x.name === m.name && x.status === 'ready'));
    if (!again || again.status !== 'ready') {
      toast(name === 'lmstudio' ? 'LM Studio started. Load the model in LM Studio, then pick it here.' : 'Started, but the model isn\'t listed yet. Try again.', 'warning');
      return false;
    }
    target = again;
  } else if (m.status === 'import') {
    log(`Adding ${m.name} to Ollama (${m.sizeGB} GB)…`);
    const res = await bridge.importLocalModel(m.path);
    if (!res.success || !res.model) { toast(res.error ?? 'Import failed', 'error'); log(`Import failed: ${res.error}`, 'error'); return false; }
    log(`Added to Ollama as ${res.model}`, 'success');
    await refreshLocalModels();
    target = { ...m, status: 'ready', provider: 'ollama', model: res.model, baseUrl: 'http://localhost:11434/v1' };
  } else if (m.status !== 'ready') {
    return false;
  }
  return useModel(target.provider, target.model, target.baseUrl || undefined);
}

export async function addModelFolder() {
  const scan = await bridge.addModelFolder();
  if (scan) set({ localScan: scan });
}

export async function removeModelFolder(path: string) {
  set({ localScan: await bridge.removeModelFolder(path) });
}

// ---------------- workspace & explorer ----------------

export async function openWorkspace() {
  const ws = await bridge.openWorkspace();
  if (!ws) return;
  set((s) => ({ workspace: { root: ws.root, name: ws.name }, tree: { ...s.tree, [ws.root]: ws.entries }, expanded: { [ws.root]: true }, view: 'explorer', sidebar: true }));
  try { localStorage.setItem('wolf-workspace', ws.root); } catch { /* ignore */ }
  log(`Opened folder ${ws.root}`);
  void refreshGit(ws.root);
}

async function loadWorkspace(root: string) {
  const entries = await bridge.listDir(root);
  if (!entries.length) return;
  set({ workspace: { root, name: basename(root) }, tree: { [root]: entries }, expanded: { [root]: true } });
  void refreshGit(root);
}

export function closeWorkspace() {
  set({ workspace: null, tree: {}, expanded: {}, git: null });
  try { localStorage.removeItem('wolf-workspace'); } catch { /* ignore */ }
}

export async function refreshGit(path: string) {
  try {
    const git = await bridge.gitInfo(path);
    set({ git: git.isRepo ? git : null });
  } catch { set({ git: null }); }
}

export async function toggleDir(path: string) {
  const open = !get().expanded[path];
  set((s) => ({ expanded: { ...s.expanded, [path]: open } }));
  if (open && !get().tree[path]) {
    const entries = await bridge.listDir(path);
    set((s) => ({ tree: { ...s.tree, [path]: entries } }));
  }
}

export function addToQueue(files: FileInfo[]) {
  if (!files?.length) return;
  const known = new Set(get().queue.map((f) => f.path));
  const fresh = files.filter((f) => !known.has(f.path));
  set((s) => ({ queue: [...s.queue, ...fresh], sidebar: true, view: 'explorer' }));
  if (fresh.length) {
    toast(`${plural(fresh.length, 'file')} added to the queue`, 'success');
    log(`Added ${plural(fresh.length, 'file')} to the queue`);
  } else toast('Already in the queue', 'warning');
}

export function removeFromQueue(path: string) {
  set((s) => ({ queue: s.queue.filter((f) => f.path !== path) }));
}

export function clearQueue() { set({ queue: [] }); }

export async function addFiles() { addToQueue(await bridge.selectFiles()); }
export async function addFolderToQueue() { addToQueue(await bridge.selectFolder()); }

export async function loadChangedFiles() {
  const root = get().workspace?.root ?? get().queue[0]?.path;
  if (!root) return toast('Open a folder from a git repository first', 'warning');
  const res = await bridge.gitChangedFiles(root);
  if (!res.success) return toast(res.error || 'Not a git repository', 'error');
  if (!res.files?.length) return toast('No changed code files', 'info');
  set({ queue: res.files });
  toast(`${plural(res.files.length, 'changed file')} loaded`, 'success');
}

// ---------------- tabs & files ----------------

export async function openFile(path: string, line?: number) {
  const tabId = `file:${path}`;
  set((s) => ({
    tabs: s.tabs.some((t) => t.id === tabId) ? s.tabs : [...s.tabs.filter((t) => t.kind !== 'welcome'), { id: tabId, kind: 'file', path }],
    activeTab: tabId,
  }));
  if (line) set({ reveal: { path, line, nonce: Date.now() } });
  if (get().files[path]?.content === undefined) await reloadFile(path);
}

export async function reloadFile(path: string) {
  const res = await bridge.readFile(path);
  set((s) => ({ files: { ...s.files, [path]: res.success ? { content: res.content } : { error: res.error } } }));
}

export function openDiff(path: string) {
  const tabId = `diff:${path}`;
  set((s) => ({
    tabs: s.tabs.some((t) => t.id === tabId) ? s.tabs : [...s.tabs.filter((t) => t.kind !== 'welcome'), { id: tabId, kind: 'diff', path }],
    activeTab: tabId,
  }));
}

export function closeTab(tabId: string) {
  set((s) => {
    const idx = s.tabs.findIndex((t) => t.id === tabId);
    let tabs = s.tabs.filter((t) => t.id !== tabId);
    if (!tabs.length) tabs = [{ id: 'welcome', kind: 'welcome' }];
    const activeTab = s.activeTab === tabId ? tabs[Math.max(0, idx - 1)]?.id ?? tabs[0].id : s.activeTab;
    return { tabs, activeTab };
  });
}

export function activePath(): string | undefined {
  const s = get();
  return s.tabs.find((t) => t.id === s.activeTab)?.path;
}

// ---------------- debugging (the agent's main job) ----------------

export async function debugFiles(paths: string[], prompt?: string) {
  let s = get();
  if (s.running) return toast('Already working. Wait for the current run to finish.', 'warning');
  if (!paths.length) return toast('Open a file or add files to the queue first', 'warning');
  // The status may be old (e.g. the user has just started Ollama): check again before refusing.
  if (s.status && !s.status.ready) { await refreshStatus(); s = get(); }
  if (s.status && !s.status.ready) {
    toast(s.status.message, 'warning');
    if (!s.status.configured) set({ settingsOpen: 'models' });
    else if (s.status.local && s.status.provider === 'ollama') void openSetup(); // no Ollama (running) yet
    return;
  }
  if (pendingPermission) {
    set({ agentPanel: true });
    return toast('Answer the question in the Agent panel first', 'warning');
  }
  const model = s.status?.model ?? s.settings?.model ?? '';
  pushAgent({ kind: 'user', text: prompt ?? (paths.length === 1 ? `Debug ${basename(paths[0])}` : `Debug ${plural(paths.length, 'file')}`) });
  // Running the tests runs the project's code: ask once per folder. The backend enforces the answer.
  const permission = await bridge.testPermission(paths, get().workspace?.root).catch(() => null);
  if (permission?.hasTests && !permission.choice && permission.folder) {
    set({ agentPanel: true });
    const itemId = pushAgent({ kind: 'permission', folder: permission.folder });
    const answer = await new Promise<TestChoice | null>((resolve) => { pendingPermission = { itemId, resolve }; });
    pendingPermission = null;
    if (!answer) return;  // new session while asking
    updateAgent(itemId, { answer } as Partial<AgentItem>);
    const saved = await bridge.setTestPermission(permission.folder, answer).catch(() => null);
    if (!saved?.success) toast(saved?.error || 'Could not save the answer', 'error');
    else if (saved.settings) set({ settings: saved.settings });
  }
  const headId = pushAgent({ kind: 'step', status: 'running', title: `Debugging with ${model}`, detail: 'Review → check → run tests → repair' });
  set({ running: { done: 0, total: paths.length }, agentPanel: true });
  paths.forEach((p) => setAnalysis(p, { status: 'running', error: undefined, result: undefined, selected: [] }));
  log(`Debugging ${plural(paths.length, 'file')} with ${model}`);

  // The agent runs in the backend (backend/agent.py); its steps are polled into the timeline.
  // A rejected call (the backend raised) must not leave the UI stuck in "Already working".
  const start = await bridge.startDebugRun(paths, get().workspace?.root)
    .catch((e: unknown) => ({ success: false, error: String(e), runId: undefined }));
  if (!start.success || !start.runId) {
    const msg = start.error || 'Could not start debugging';
    paths.forEach((p) => setAnalysis(p, { status: 'error', error: msg }));
    updateAgent(headId, { status: 'error', title: 'Could not start', detail: msg } as Partial<AgentItem>);
    set({ running: null });
    return toast(msg, 'error');
  }
  set({ runId: start.runId });
  const shown = new Map<number, number>(); // backend step id -> timeline item id
  let status: DebugRunStatus = { success: false, done: true, steps: [] };
  for (;;) {
    try {
      status = await bridge.debugRunStatus(start.runId);
    } catch (e) {
      status = { success: false, done: true, steps: [], error: String(e) };
    }
    if (!status.success) break;
    for (const step of status.steps) {
      const item = { kind: 'step' as const, status: step.status, title: step.title, detail: step.detail || undefined, path: step.path ?? undefined };
      const id = shown.get(step.id);
      if (id === undefined) shown.set(step.id, pushAgent(item));
      else updateAgent(id, item as Partial<AgentItem>);
    }
    const reviewed = new Set(status.steps.filter((x) => x.path && x.status !== 'running' && !x.title.startsWith('Fixing') && !x.title.startsWith('Fixed')).map((x) => x.path));
    set({ running: { done: Math.min(reviewed.size, paths.length), total: paths.length } });
    if (status.done) break;
    await new Promise((r) => setTimeout(r, 400));
  }
  set({ runId: null });

  let issues = 0, fixes = 0, failed = 0;
  const files = status.result?.files ?? {};
  for (const path of paths) {
    const name = basename(path);
    const result = files[path];
    if (!result || !result.success) {
      failed++;
      const msg = result?.error || status.error || 'Not analyzed';
      setAnalysis(path, { status: 'error', error: msg });
      log(`${name}: ${msg}`, 'error');
      continue;
    }
    issues += result.errors.length;
    setAnalysis(path, { status: 'done', result, selected: result.hunks.map((h) => h.id) });
    set((st) => ({ files: { ...st.files, [path]: { content: result.code } } }));
    if (result.hunks.length) { fixes++; pushAgent({ kind: 'fix', path }); }
    (result.warnings || []).forEach((w) => log(`${name}: ${w}`, 'warning'));
    log(`${name}: ${plural(result.errors.length, 'issue')}, ${plural(result.hunks.length, 'change')}`, 'success');
  }

  const tests = status.result?.tests;
  if (tests) {
    const still = tests.after.failed.map((t) => t.split('::').pop()).join(', ');
    pushAgent({
      kind: 'step', status: tests.broken.length ? 'error' : 'done',
      title: `Tests: ${tests.before.passed} → ${tests.after.passed} passing`,
      detail: [`${plural(tests.fixed.length, 'test')} fixed`, tests.after.failed.length ? `still failing: ${still}` : 'all tests pass',
               tests.broken.length ? `broken: ${tests.broken.length}` : ''].filter(Boolean).join(' · '),
    });
    log(`Tests before: ${tests.before.summary}. After the proposed fixes: ${tests.after.summary}`, tests.broken.length ? 'warning' : 'success');
  }
  const summary = [plural(issues, 'issue'), fixes ? `${fixes} ${fixes === 1 ? 'fix' : 'fixes'} to review` : 'nothing to change'];
  if (failed) summary.push(`${failed} failed`);
  updateAgent(headId, { status: status.error ? 'error' : 'done', title: `Debugged with ${model}`, detail: status.error || undefined } as Partial<AgentItem>);
  pushAgent({ kind: 'step', status: failed && failed === paths.length ? 'error' : 'done', title: 'Done', detail: summary.join(' · ') });
  set({ running: null, panelTab: issues ? 'problems' : get().panelTab });
  toast(`Done · ${summary.join(' · ')}`, failed ? 'warning' : 'success');
  // A single file with a fix: show the diff right away.
  if (paths.length === 1 && get().analyses[paths[0]]?.result?.hunks.length) openDiff(paths[0]);
}

let pendingPermission: { itemId: number; resolve: (answer: TestChoice | null) => void } | null = null;

/** The buttons on the "Run this project's tests?" question in the Agent panel. */
export function answerTestPermission(itemId: number, answer: TestChoice) {
  if (pendingPermission?.itemId === itemId) pendingPermission.resolve(answer);
}

/** Settings → Analysis: change or forget the answer for a folder ('' asks again next time). */
export async function setTestPermission(folder: string, choice: TestChoice | '') {
  const res = await bridge.setTestPermission(folder, choice);
  if (res.success && res.settings) set({ settings: res.settings });
  else toast(res.error || 'Could not save', 'error');
}

export function stopDebug() {
  const id = get().runId;
  if (id) {
    void bridge.cancelDebugRun(id);
    toast('Stopping after the current step…', 'info');
  }
}

export function debugActive() {
  const path = activePath();
  if (path) return debugFiles([path]);
  if (get().queue.length) return debugFiles(get().queue.map((f) => f.path));
  toast('Open a file or add files to the queue first', 'warning');
}

export async function debugWorkspace() {
  const root = get().workspace?.root;
  if (!root) return toast('Open a folder first', 'warning');
  const files = await bridge.filesFromPaths([root]);
  if (files.length > 25 && !confirm(`Analyze all ${files.length} code files in ${basename(root)}? This sends each file to the model.`)) return;
  await debugFiles(files.map((f) => f.path), `Debug the whole ${basename(root)} folder`);
}

export function toggleHunk(path: string, hunkId: number) {
  const a = get().analyses[path];
  if (!a) return;
  const selected = a.selected.includes(hunkId) ? a.selected.filter((x) => x !== hunkId) : [...a.selected, hunkId];
  setAnalysis(path, { selected });
}

export async function acceptFix(path: string, all = true) {
  const a = get().analyses[path];
  if (!a?.result) return;
  const ids = all ? null : a.selected;
  if (ids && !ids.length) return toast('Select at least one change', 'warning');
  const res = await bridge.applyFix(path, ids);
  if (!res.success) {
    toast(res.error || 'Could not apply the fix', 'error');
    log(`${basename(path)}: ${res.error}`, 'error');
    return;
  }
  setAnalysis(path, { status: 'applied' });
  await reloadFile(path);
  log(`Applied ${plural(res.applied ?? 0, 'change')} to ${basename(path)} (backup saved)`, 'success');
  toast(`Fix applied to ${basename(path)}`, 'success');
  pushAgent({ kind: 'step', status: 'done', title: `Edited ${basename(path)}`, detail: `${plural(res.applied ?? 0, 'change')} applied · backup saved`, path });
  closeTab(`diff:${path}`);
  void openFile(path);
  void refreshUndo();
}

export async function rejectFix(path: string) {
  await bridge.rejectFix(path);
  setAnalysis(path, { status: 'rejected' });
  closeTab(`diff:${path}`);
  log(`Rejected the fix for ${basename(path)}`);
  pushAgent({ kind: 'step', status: 'info', title: `Rejected changes to ${basename(path)}`, detail: 'File not modified', path });
}

export async function revertLast() {
  let res = await bridge.revertLast(false);
  if (!res.success && res.needsConfirm) {
    if (!confirm(`${res.error}\n\nRevert anyway?`)) return;
    res = await bridge.revertLast(true);
  }
  if (res.success) {
    toast(`Reverted ${res.name}`, 'success');
    log(`Reverted ${res.name} to its state before the fix`, 'success');
    if (res.path) void reloadFile(res.path);
  } else toast(res.error || 'Nothing to revert', 'warning');
  void refreshUndo();
}

export async function commitFixes() {
  if (!confirm('Commit the fixes applied in this session to a new git branch (wolf-code/fixes-…)? Your current branch is left as it is.')) return;
  const res = await bridge.commitFixes();
  (res.results || []).forEach((r) => {
    if (r.success) {
      log(`${r.repo}: committed ${plural(r.files ?? 0, 'file')} to ${r.branch}`, 'success');
      toast(`Committed to ${r.branch}`, 'success');
    } else log(`${r.repo}: ${r.error}`, 'error');
  });
  (res.skipped || []).forEach((x) => log(`Skipped ${x}`, 'warning'));
  if (!res.success) toast(res.error || 'Commit failed', 'error');
  void refreshUndo();
}

// ---------------- agent chat ----------------

export async function askAgent(question: string) {
  const path = activePath();
  if (!path) {
    pushAgent({ kind: 'user', text: question });
    pushAgent({ kind: 'assistant', text: 'Open a file first. I answer questions about the file in the active tab. You can also press **Debug** to analyze it.' });
    return;
  }
  const history = get().chats[path] ?? [];
  pushAgent({ kind: 'user', text: question, file: basename(path) });
  const thinking = pushAgent({ kind: 'thinking' });
  set({ asking: true });
  const res = await bridge.ask(path, question, history).catch((e) => ({ success: false, error: String(e), answer: '' }));
  set((s) => ({ asking: false, agent: s.agent.filter((a) => a.id !== thinking) }));
  if (res.success && res.answer) {
    pushAgent({ kind: 'assistant', text: res.answer });
    set((s) => ({ chats: { ...s.chats, [path]: [...history, { role: 'user', content: question }, { role: 'assistant', content: res.answer! }] } }));
  } else {
    pushAgent({ kind: 'step', status: 'error', title: 'Could not answer', detail: res.error });
  }
}

export function newSession() {
  pendingPermission?.resolve(null);
  set({ agent: [], chats: {}, analyses: {}, tabs: [{ id: 'welcome', kind: 'welcome' }], activeTab: 'welcome' });
  log('New session started');
}

// ---------------- report ----------------

export async function exportReport() {
  const analyses = Object.values(get().analyses).filter((a) => a.result);
  if (!analyses.length) return toast('Nothing to export yet', 'warning');
  const rows = analyses.map((a) => {
    const r = a.result!;
    const items = r.errors.map((e) => `<li><b class="${e.severity}">${e.severity}</b> Line ${e.line} · ${escapeHtml(e.type)}: ${escapeHtml(e.description)}<br><i>${escapeHtml(e.fix)}</i></li>`).join('');
    return `<section><h2>${escapeHtml(basename(a.path))}</h2><p class="path">${escapeHtml(a.path)}</p><p>${escapeHtml(r.summary)}</p><ul>${items || '<li>No issues</li>'}</ul></section>`;
  }).join('');
  const html = `<!doctype html><html><head><meta charset="utf-8"><title>Wolf Code report</title><style>
body{font:14px/1.5 system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;color:#17181c}
h1{font-size:20px}h2{font-size:15px;margin:28px 0 2px}.path{color:#878c99;font-size:12px;margin:0 0 8px}
li{margin:6px 0}b{font-size:11px;text-transform:uppercase;padding:1px 6px;border-radius:4px;margin-right:6px}
.high{background:#fde2e4;color:#b4232f}.medium{background:#fdf0d5;color:#8a5a00}.low{background:#e0ecfd;color:#1d4fb0}i{color:#4f5461}
</style></head><body><h1>Wolf Code report</h1><p>${new Date().toLocaleString()} · ${escapeHtml(get().status?.model ?? '')}</p>${rows}</body></html>`;
  const ok = await bridge.saveReport(`wolf_code_report_${new Date().toISOString().slice(0, 10)}.html`, html);
  if (ok) toast('Report saved', 'success');
}

// ---------------- layout ----------------

export const toggle = {
  sidebar: () => set((s) => ({ sidebar: !s.sidebar })),
  panel: () => set((s) => ({ panel: !s.panel })),
  agent: () => set((s) => ({ agentPanel: !s.agentPanel })),
  palette: (open?: boolean) => set((s) => ({ paletteOpen: open ?? !s.paletteOpen })),
  settings: (section: SettingsSection | null = 'models') => set({ settingsOpen: section }),
  view: (view: State['view']) => set((s) => (s.view === view && s.sidebar ? { sidebar: false } : { view, sidebar: true })),
  panelTab: (panelTab: State['panelTab']) => set({ panelTab, panel: true }),
};

// ---------------- demo (screenshots, ?mock=demo) ----------------

async function runDemo() {
  // ?mock=demo[&theme=light][&show=settings-models|settings-local|palette|file|welcome|ask|permission|idle]
  const params = new URLSearchParams(location.search);
  const theme = params.get('theme');
  if (theme === 'light' || theme === 'dark') applyTheme(theme);
  const show = params.get('show') ?? '';
  if (show === 'welcome') return;
  await loadWorkspace('C:\\Projects\\shop-api');
  await toggleDir('C:\\Projects\\shop-api\\src');
  await openFile('C:\\Projects\\shop-api\\orders.py');
  await openFile('C:\\Projects\\shop-api\\app.py');
  const debugging = debugFiles(['C:\\Projects\\shop-api\\app.py']);
  if (show === 'permission') return;  // the run waits for the "Run this project's tests?" answer
  await debugging;
  if (show === 'file' || show === 'ask') useStore.setState({ activeTab: 'file:C:\\Projects\\shop-api\\app.py' });
  if (show === 'ask') await askAgent('Why is line 6 a bug?');
  if (show.startsWith('settings-')) toggle.settings(show.slice(9) as SettingsSection);
  if (show === 'palette') toggle.palette(true);
}

// Hooks used by main.py (drag & drop) through evaluate_js.
window.handleFolderFiles = (files) => addToQueue(files);
window.showToast = (message, kind) => toast(message, (kind as Toast['kind']) || 'info');
