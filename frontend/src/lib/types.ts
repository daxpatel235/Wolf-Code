export type Severity = 'high' | 'medium' | 'low';
export type Theme = 'system' | 'dark' | 'light';
export type Checks = { bugs: boolean; security: boolean; performance: boolean; style: boolean };

export interface FileInfo { name: string; path: string; size: number; language: string }

export interface Entry { name: string; path: string; isDir: boolean; supported?: boolean; language?: string }

export interface Workspace { root: string; name: string; entries: Entry[] }

export interface Issue {
  line: number;
  type: string;
  category: string;
  severity: Severity;
  description: string;
  fix: string;
}

export interface Hunk {
  id: number;
  oldStart: number;
  newStart: number;
  before: string[];
  beforeStart: number;
  removed: string[];
  added: string[];
  after: string[];
}

export interface AnalysisResult {
  success: boolean;
  error?: string;
  errors: Issue[];
  summary: string;
  warnings: string[];
  chunks: number;
  cached: boolean;
  language: string;
  code: string;
  fixed: string;
  hunks: Hunk[];
  analyzeOnly: boolean;
}

/** One step of a debug agent run, as shown in the agent timeline. */
export interface RunStep {
  id: number;
  title: string;
  status: 'running' | 'done' | 'error' | 'info';
  detail: string;
  path: string | null;
}

/** Test results before and after the agent's fixes (only when the project has tests). */
export interface TestReport {
  before: { summary: string; passed: number; failed: string[] };
  after: { summary: string; passed: number; failed: string[] };
  fixed: string[];
  broken: string[];
  runs: number;
}

export interface DebugRunStatus {
  success: boolean;
  error?: string;
  done: boolean;
  steps: RunStep[];
  result?: { files: Record<string, AnalysisResult>; tests: TestReport | null } | null;
}

export interface Settings {
  provider: string;
  provider_name: string;
  model: string;
  local: boolean;
  has_key: boolean;
  key_hint: string;
  key_source: string;
  temperature: number;
  concurrency: number;
  /** 0 = automatic (from the model and GPU memory). */
  context_tokens?: number;
  analyze_only: boolean;
  skip_unchanged: boolean;
  checks: Checks;
  theme: Theme;
  models: Record<string, string>;
  base_urls: Record<string, string>;
  model_dirs?: string[];
  /** Folder -> whether Debug may run its tests (and with them the project's code). */
  test_folders?: Record<string, TestChoice>;
  /** Closing Wolf Code unloads the local models it loaded. */
  unload_on_exit?: boolean;
  /** Ask about a model Wolf Code loaded once it sat unused this long; 0 = never. */
  idle_minutes?: number;
  /** The first-launch setup was finished or skipped. */
  setup_done?: boolean;
}

/** A local model Wolf Code loaded that is still in memory but unused. */
export interface IdleModel {
  id: string;
  provider: string;
  model: string;
  idleMinutes: number;
}

/** A local model being loaded into memory. */
export interface ModelLoad {
  provider: string;
  model: string;
  seconds: number;
  /** Size of the model file; null if unknown. */
  sizeBytes: number | null;
  /** Share of the model file read so far (0..1); null where it can't be measured. */
  progress: number | null;
}

/** The last load that finished (reported for a few seconds). */
export interface ModelLoadDone {
  provider: string;
  model: string;
  seconds: number;
  ok: boolean;
  error: string;
  sizeBytes: number | null;
  /** How much of the model sits in GPU memory; the rest runs from RAM, slower. */
  gpuPercent: number | null;
  /** Seconds since it finished. */
  ago: number;
}

/** Installing Ollama or downloading a model from the setup screen. */
export interface SetupJob {
  kind: 'install' | 'pull';
  /** checking | downloading | installing | starting | preparing | finishing | done | cancelled | error */
  phase: string;
  detail: string;
  done: number;
  total: number;
  /** Bytes per second, smoothed. */
  speed: number;
  finished: boolean;
  ok: boolean;
  cancelled: boolean;
  error: string;
  /** Unix time (seconds) the job started. */
  startedAt: number;
  model?: string;
  version?: string;
}

/** What the first-launch setup needs to know. */
export interface SetupInfo {
  /** Show the setup on its own: it was never finished and no model is usable. */
  needed: boolean;
  platform: string;
  /** Wolf Code can install Ollama on this system itself. */
  canInstall: boolean;
  installLocation: string;
  ollama: { installed: boolean; running: boolean; models: string[] };
  lmstudio: boolean;
  /** e.g. "NVIDIA GeForce RTX 2050 · 4 GB". */
  accelerator: string;
  recommendations: Recommendation[];
  job: SetupJob | null;
}

export interface ModelLoadStatus {
  loading: ModelLoad[];
  last: ModelLoadDone | null;
}

/** 'run': Debug runs the folder's tests; 'check': fixes are only checked, nothing is run. */
export type TestChoice = 'run' | 'check';

export interface TestPermission {
  /** The folder whose tests Debug would run ('' for scattered files). */
  folder: string;
  hasTests: boolean;
  /** '' = not asked yet. */
  choice: TestChoice | '';
}

export interface ProviderInfo {
  id: string;
  name: string;
  local: boolean;
  hasKey: boolean;
  keyHint: string;
  keySource: string;
  configured: boolean;
  model: string;
  suggestedModels: string[];
  keyUrl: string;
  keyPrefix: string;
  baseUrl: string;
}

export interface Status {
  provider: string;
  providerName: string;
  model: string;
  local: boolean;
  online: boolean;
  configured: boolean;
  ready: boolean;
  message: string;
}

export interface Recommendation {
  model: string;
  sizeGB: number;
  quality: number;
  note: string;
  fit: 'gpu' | 'split' | 'cpu' | 'too-big';
  speed: string;
  pick: '' | 'fast' | 'quality';
  moe?: boolean;
  /** Ceiling on generation speed here: memory bandwidth / model size. */
  maxTokS?: number;
}

/** null = not reported by this GPU / driver. */
type N = number | null | undefined;

export interface Gpu {
  id?: string;
  index?: number;
  name: string;
  shortName?: string;
  vendor: string;
  vramMB: number;
  freeMB: number;
  usedMB?: N;
  accel: string;
  integrated?: boolean;
  driver?: string;
  cuda?: string;
  computeCap?: string;
  arch?: string;
  busWidth?: N;
  bandwidthGBs?: N;
  cores?: N;
  smClockMaxMHz?: N;
  memClockMaxMHz?: N;
  smClockMHz?: N;
  memClockMHz?: N;
  pcieGen?: N;
  pcieWidth?: N;
  pcieGenMax?: N;
  pcieWidthMax?: N;
  utilPct?: N;
  memUtilPct?: N;
  tempC?: N;
  powerW?: N;
  powerLimitW?: N;
  fanPct?: N;
  pstate?: string;
  live?: boolean;
}

export interface Accelerator {
  kind: 'apple' | 'gpu' | 'cpu';
  /** 'Apple M4 Pro', 'RTX 4090', '2× RTX 3090', 'CPU only' */
  name: string;
  memoryGB: number;
  memoryKind: string;
  /** Memory the GPU can hold models in. */
  usableGB: number;
  bandwidthGBs: N;
  count: number;
  vendor?: string;
  /** 'Apple M4 Pro · 48 GB unified memory', 'RTX 4090 · 24 GB' */
  label: string;
}

export interface AppleChip {
  chip: string;
  chipShort: string;
  gpuCores: N;
  perfCores: N;
  effCores: N;
  unifiedGB: number;
  gpuUsableGB: number;
  wiredLimitSet: boolean;
  bandwidthGBs: N;
}

export interface LoadedModel {
  name: string;
  sizeGB: number;
  vramGB: number;
  gpuPct: number;
  params: string;
  quant: string;
  context: N;
  expiresAt: string;
}

export interface HardwareLive {
  time: number;
  gpus: (Partial<Gpu> & { id?: string })[];
  ramGB: number;
  freeRamGB: number;
  cpuPct: N;
  ollama: LoadedModel[];
  error?: string;
}

/** How the active model is used (backend/model_profile.py). */
export interface ModelProfile {
  provider: string;
  model: string;
  local: boolean;
  tier: 'small' | 'large' | 'cloud';
  context: number;
  trainedContext: N;
  maxOutput: number;
  chunkChars: number;
  replyFormat: 'code_block' | 'json';
  parallel: number;
  paramsB: N;
  moe: boolean;
  quant: string;
  sizeGB: N;
  freeGB: N;
  notes: string[];
  error?: string;
}

export interface Hardware {
  accelerator?: Accelerator;
  apple?: AppleChip | null;
  gpus: Gpu[];
  bestGpu: string;
  vramGB: number;
  ramGB: number;
  freeRamGB: number;
  cpu: string;
  cores: number;
  os: string;
  recommendations: Recommendation[];
  ollama: { installed: boolean; running: boolean; models: string[] };
}

/** A model found on this PC (any app's download, or served by a running local server). */
export interface LocalModel {
  key: string;
  name: string;
  detail: string;
  source: 'ollama' | 'lmstudio' | 'jan' | 'gpt4all' | 'huggingface' | 'folder' | 'server';
  sourceName: string;
  format: 'gguf' | 'ollama' | 'safetensors' | 'server';
  path: string;
  sizeGB: number;
  params: string;
  quant: string;
  arch: string;
  contextLength: number;
  moe: boolean;
  placeholder: boolean;
  /** ready: usable now · start: start Ollama/LM Studio first · import: register with Ollama · needs-runtime: install Ollama · cloud-file: OneDrive file not on disk */
  status: 'ready' | 'start' | 'import' | 'needs-runtime' | 'cloud-file';
  provider: string;
  baseUrl: string;
  model: string;
  fit: '' | 'gpu' | 'split' | 'cpu' | 'too-big';
  speed: string;
}

export interface LocalScan {
  models: LocalModel[];
  servers: { id: string; name: string; port: number; provider: string; baseUrl: string; count: number }[];
  runtimes: { ollama: { installed: boolean }; lmstudio: { installed: boolean; cli: boolean } };
  searched: string[];
  ollamaStores: string[];
  deep: boolean;
  partial: boolean;
  seconds: number;
}

export interface GitInfo { isRepo: boolean; name?: string; branch?: string; root?: string; error?: string }

export interface ChatTurn { role: 'user' | 'assistant'; content: string }
