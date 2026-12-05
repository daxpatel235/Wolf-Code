// A fake Python bridge so the UI runs in a plain browser: `npm run dev`, screenshots and the UI smoke test.
// Open the built app with ?mock to force it. ?mock=demo also opens a sample project and runs a debug.
import type {
  AnalysisResult, Entry, Gpu, Hardware, HardwareLive, LocalModel, LocalScan, ModelProfile, ProviderInfo, RunStep,
  Settings, SetupInfo, SetupJob, TestReport,
} from './types';

const ROOT = 'C:\\Projects\\shop-api';
const sep = '\\';
const delay = <T>(value: T, ms = 120) => new Promise<T>((r) => setTimeout(() => r(value), ms));

const FILES: Record<string, string> = {
  [`${ROOT}${sep}app.py`]: [
    'import json',
    'from orders import total_price',
    '',
    '',
    'def load_config(path):',
    '    f = open(path)',
    '    data = json.load(f)',
    '    return data',
    '',
    '',
    'def average(values):',
    '    return sum(values) / len(values)',
    '',
    '',
    'def main():',
    '    cfg = load_config("config.json")',
    '    print(average(cfg["scores"]))',
    '    print(total_price(cfg["cart"]))',
    '',
    '',
    'if __name__ == "__main__":',
    '    main()',
    '',
  ].join('\n'),
  [`${ROOT}${sep}orders.py`]: [
    'def total_price(cart):',
    '    total = 0',
    '    for item in cart:',
    '        total += item["price"] * item["qty"]',
    '    return total',
    '',
  ].join('\n'),
  [`${ROOT}${sep}src${sep}server.ts`]: [
    "import express from 'express';",
    '',
    'const app = express();',
    '',
    "app.get('/user/:id', async (req, res) => {",
    '  const user = await db.query(`SELECT * FROM users WHERE id = ${req.params.id}`);',
    '  res.json(user);',
    '});',
    '',
    'app.listen(3000);',
    '',
  ].join('\n'),
  [`${ROOT}${sep}README.md`]: '# shop-api\n\nA tiny demo project.\n',
};

const FIXES: Record<string, { fixed: string; analysis: Omit<AnalysisResult, 'code' | 'fixed' | 'hunks'> }> = {
  [`${ROOT}${sep}app.py`]: {
    fixed: FILES[`${ROOT}${sep}app.py`]
      .replace('    f = open(path)\n    data = json.load(f)\n    return data', '    with open(path) as f:\n        return json.load(f)')
      .replace('    return sum(values) / len(values)', '    if not values:\n        return 0\n    return sum(values) / len(values)'),
    analysis: {
      success: true, cached: false, chunks: 1, warnings: [], language: 'Python', analyzeOnly: false,
      summary: 'The config file is never closed, and average() crashes on an empty list.',
      errors: [
        { line: 6, type: 'Resource leak', category: 'bugs', severity: 'high', description: 'The file opened in load_config() is never closed.', fix: 'Open it with a with-statement.' },
        { line: 12, type: 'ZeroDivisionError', category: 'bugs', severity: 'medium', description: 'average([]) divides by zero.', fix: 'Return 0 for an empty list.' },
        { line: 16, type: 'Missing error handling', category: 'bugs', severity: 'low', description: 'A missing config.json raises FileNotFoundError.', fix: 'Catch it and show a clear message.' },
      ],
    },
  },
  [`${ROOT}${sep}src${sep}server.ts`]: {
    fixed: FILES[`${ROOT}${sep}src${sep}server.ts`].replace(
      '  const user = await db.query(`SELECT * FROM users WHERE id = ${req.params.id}`);',
      "  const user = await db.query('SELECT * FROM users WHERE id = $1', [req.params.id]);",
    ),
    analysis: {
      success: true, cached: false, chunks: 1, warnings: [], language: 'TypeScript', analyzeOnly: false,
      summary: 'User input is concatenated into SQL.',
      errors: [
        { line: 6, type: 'SQL injection', category: 'security', severity: 'high', description: 'req.params.id is inserted into the SQL string.', fix: 'Use a parameterized query.' },
      ],
    },
  },
};

// The real backend computes these (backend/diffing.py); the demo data lists them by hand.
const HUNKS: Record<string, AnalysisResult['hunks']> = {
  [`${ROOT}${sep}app.py`]: [
    { id: 0, oldStart: 6, newStart: 6, before: [], beforeStart: 6,
      removed: ['    f = open(path)', '    data = json.load(f)', '    return data'],
      added: ['    with open(path) as f:', '        return json.load(f)'], after: [] },
    { id: 1, oldStart: 12, newStart: 11, before: [], beforeStart: 12, removed: [],
      added: ['    if not values:', '        return 0'], after: [] },
  ],
  [`${ROOT}${sep}src${sep}server.ts`]: [
    { id: 0, oldStart: 6, newStart: 6, before: [], beforeStart: 6,
      removed: ['  const user = await db.query(`SELECT * FROM users WHERE id = ${req.params.id}`);'],
      added: ["  const user = await db.query('SELECT * FROM users WHERE id = $1', [req.params.id]);"], after: [] },
  ],
};

function tree(dir: string): Entry[] {
  const names = new Set<string>();
  const entries: Entry[] = [];
  for (const p of Object.keys(FILES)) {
    if (!p.startsWith(dir + sep)) continue;
    const rest = p.slice(dir.length + 1);
    const first = rest.split(sep)[0];
    if (names.has(first)) continue;
    names.add(first);
    const isDir = rest.includes(sep);
    const lang = first.endsWith('.py') ? 'Python' : first.endsWith('.ts') ? 'TypeScript' : 'Unknown';
    entries.push({ name: first, path: dir + sep + first, isDir, supported: !isDir && lang !== 'Unknown', language: lang });
  }
  return entries.sort((x, y) => Number(y.isDir) - Number(x.isDir) || x.name.localeCompare(y.name));
}

const PROVIDERS: ProviderInfo[] = [
  ['anthropic', 'Anthropic', false, true, 'claude-opus-5-5', ['claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5']],
  ['openai', 'OpenAI', false, false, 'gpt-5', ['gpt-5', 'gpt-5-mini']],
  ['gemini', 'Google Gemini', false, false, 'gemini-2.5-pro', ['gemini-2.5-pro']],
  ['groq', 'Groq', false, true, 'llama-3.3-70b-versatile', ['llama-3.3-70b-versatile']],
  ['openrouter', 'OpenRouter', false, false, 'openrouter/auto', ['openrouter/auto']],
  ['deepseek', 'DeepSeek', false, false, 'deepseek-chat', ['deepseek-chat']],
  ['mistral', 'Mistral', false, false, 'mistral-large-latest', ['mistral-large-latest']],
  ['xai', 'xAI', false, false, 'grok-4', ['grok-4']],
  ['ollama', 'Ollama (local)', true, false, 'qwen2.5-coder:3b', ['qwen2.5-coder:7b', 'qwen2.5-coder:3b']],
  ['lmstudio', 'LM Studio (local)', true, false, '', []],
].map(([id, name, local, hasKey, model, models]) => ({
  id: id as string, name: name as string, local: local as boolean, hasKey: hasKey as boolean,
  keyHint: hasKey ? 'sk-a…9f2c' : '', keySource: hasKey ? 'settings' : '', configured: (local as boolean) || (hasKey as boolean),
  model: model as string, suggestedModels: models as string[], keyUrl: 'https://example.com', keyPrefix: '',
  baseUrl: local ? 'http://localhost:11434/v1' : '',
}));

const RTX: Gpu = {
  id: 'NVIDIA-0', index: 0, name: 'NVIDIA GeForce RTX 2050', shortName: 'RTX 2050', vendor: 'NVIDIA', accel: 'CUDA',
  integrated: false, driver: '610.88', cuda: '13.3', computeCap: '8.6', arch: 'Ampere', vramMB: 4096, freeMB: 3786,
  usedMB: 310, busWidth: 64, bandwidthGBs: 112, cores: 2048, smClockMaxMHz: 2100, memClockMaxMHz: 7001,
  smClockMHz: 727, memClockMHz: 810, pcieGen: 3, pcieWidth: 8, pcieGenMax: 3, pcieWidthMax: 16, utilPct: 3,
  memUtilPct: 1, tempC: 47, powerW: 4.2, powerLimitW: 50, fanPct: null, pstate: 'P5', live: true,
};
const HARDWARE: Hardware = {
  accelerator: { kind: 'gpu', name: 'RTX 2050', memoryGB: 4, memoryKind: 'VRAM', usableGB: 3.6, bandwidthGBs: 112,
                 count: 1, vendor: 'NVIDIA', label: 'RTX 2050 · 4 GB' },
  apple: null,
  gpus: [
    RTX,
    { id: 'AMD-0', index: 0, name: 'AMD Radeon(TM) Graphics', shortName: 'Radeon Graphics', vendor: 'AMD', vramMB: 512,
      freeMB: 512, accel: 'shared memory', integrated: true, live: false },
  ],
  bestGpu: 'RTX 2050', vramGB: 4, ramGB: 15.4, freeRamGB: 7.9,
  cpu: 'AMD Ryzen 5 5600H with Radeon Graphics', cores: 12, os: 'Windows 11',
  recommendations: [
    { model: 'qwen2.5-coder:1.5b', sizeGB: 1, quality: 3, note: 'Very fast, simple fixes only', fit: 'gpu', speed: 'fast', pick: '', maxTokS: 112 },
    { model: 'qwen2.5-coder:3b', sizeGB: 1.9, quality: 5, note: 'Fast single-file bug finding', fit: 'gpu', speed: 'fast', pick: '', maxTokS: 59 },
    { model: 'qwen3:4b', sizeGB: 2.6, quality: 6, note: 'Good reasoning and tool use for its size', fit: 'gpu', speed: 'fast', pick: 'fast', maxTokS: 43 },
    { model: 'qwen2.5-coder:7b', sizeGB: 4.7, quality: 7, note: 'Best quality for 6-8 GB GPUs', fit: 'split', speed: 'medium', pick: '' },
    { model: 'qwen2.5-coder:14b', sizeGB: 9, quality: 8, note: 'High quality for 12-16 GB GPUs', fit: 'split', speed: 'medium', pick: 'quality' },
    { model: 'gpt-oss:20b', sizeGB: 14, quality: 8, note: 'OpenAI open-weight reasoning model, mixture-of-experts', fit: 'too-big', speed: '', pick: '', moe: true },
    { model: 'devstral:24b', sizeGB: 14, quality: 8, note: 'Coding agent model for 16-24 GB GPUs', fit: 'too-big', speed: '', pick: '' },
  ],
  ollama: { installed: true, running: true, models: ['qwen2.5-coder:3b', 'qwen2.5-coder:7b'] },
};

function mockLive(): HardwareLive {
  const t = Date.now() / 1000;
  const util = Math.round(55 + 40 * Math.sin(t / 3));
  return {
    time: t, cpuPct: Math.round(20 + 10 * Math.sin(t / 5)), ramGB: 15.4, freeRamGB: 6.1,
    gpus: [{ ...RTX, utilPct: util, usedMB: 3410, freeMB: 686, powerW: 12 + util / 3, tempC: 61, smClockMHz: 1830, memClockMHz: 7001, pstate: 'P0' }],
    ollama: [{ name: 'qwen2.5-coder:3b', sizeGB: 2.4, vramGB: 2.4, gpuPct: 100, params: '3.1B', quant: 'Q4_K_M',
               context: 8192, expiresAt: '' }],
  };
}

const PROFILE: ModelProfile = {
  provider: 'ollama', model: 'qwen2.5-coder:3b', local: true, tier: 'small', context: 32768, trainedContext: 32768,
  maxOutput: 16384, chunkChars: 6000, replyFormat: 'code_block', parallel: 1, paramsB: 3.1, moe: false,
  quant: 'Q4_K_M', sizeGB: 1.8, freeGB: 3.6, notes: [],
};

const lm = (m: Partial<LocalModel>): LocalModel => ({
  key: m.name ?? '', name: '', detail: '', source: 'folder', sourceName: 'Folder', format: 'gguf', path: '', sizeGB: 0,
  params: '', quant: '', arch: '', contextLength: 0, moe: false, placeholder: false, status: 'ready', provider: '',
  baseUrl: '', model: '', fit: '', speed: '', ...m,
});
const LOCAL_SCAN: LocalScan = {
  models: [
    lm({ name: 'qwen2.5-coder:3b', detail: 'Qwen2.5 Coder 3B Instruct', source: 'ollama', sourceName: 'Ollama', format: 'ollama', sizeGB: 1.8, params: '3B', quant: 'Q4_K_M', arch: 'qwen2', contextLength: 32768, status: 'ready', provider: 'ollama', baseUrl: 'http://localhost:11434/v1', model: 'qwen2.5-coder:3b', fit: 'gpu', speed: 'fast' }),
    lm({ name: 'qwen2.5-coder:7b', detail: 'Qwen2.5 Coder 7B Instruct', source: 'ollama', sourceName: 'Ollama', format: 'ollama', sizeGB: 4.4, params: '7B', quant: 'Q4_K_M', arch: 'qwen2', contextLength: 32768, status: 'ready', provider: 'ollama', baseUrl: 'http://localhost:11434/v1', model: 'qwen2.5-coder:7b', fit: 'split', speed: 'medium' }),
    lm({ name: 'Phi-4-mini-instruct-Q4_K_M', detail: 'Phi 4 Mini Instruct', source: 'lmstudio', sourceName: 'LM Studio', path: 'C:\\Users\\dev\\.lmstudio\\models\\lmstudio-community\\Phi-4-mini-instruct-GGUF\\Phi-4-mini-instruct-Q4_K_M.gguf', sizeGB: 2.3, params: '3.8B', quant: 'Q4_K_M', arch: 'phi3', status: 'import', provider: 'ollama', fit: 'gpu', speed: 'fast' }),
    lm({ name: 'Meta-Llama-3.1-8B-Instruct-Q5_K_M', detail: 'Meta Llama 3.1 8B Instruct', source: 'folder', sourceName: 'Folder', path: 'D:\\AI\\models\\Meta-Llama-3.1-8B-Instruct-Q5_K_M.gguf', sizeGB: 5.3, params: '8B', quant: 'Q5_K_M', arch: 'llama', status: 'import', provider: 'ollama', fit: 'split', speed: 'medium' }),
  ],
  servers: [{ id: 'ollama', name: 'Ollama', port: 11434, provider: 'ollama', baseUrl: 'http://localhost:11434/v1', count: 2 }],
  runtimes: { ollama: { installed: true }, lmstudio: { installed: true, cli: false } },
  searched: ['C:\\Users\\dev\\.lmstudio\\models', 'C:\\Users\\dev\\Downloads', 'D:\\AI\\models'],
  ollamaStores: ['C:\\Users\\dev\\.ollama\\models'],
  deep: false, partial: false, seconds: 1.2,
};

const runs: Record<string, { started: number; paths: string[] }> = {};
let runCounter = 0;

export function createMockApi() {
  const settings: Settings = {
    provider: 'anthropic', provider_name: 'Anthropic', model: 'claude-opus-5-5', local: false,
    has_key: true, key_hint: 'sk-a…9f2c', key_source: 'settings', temperature: 0.2, concurrency: 3,
    analyze_only: false, skip_unchanged: true, checks: { bugs: true, security: true, performance: true, style: false },
    theme: 'system', models: {}, base_urls: {},
    test_folders: new URLSearchParams(location.search).get('show') === 'permission' ? {} : { [ROOT]: 'run' },
    unload_on_exit: true, idle_minutes: 10,
  };
  let idle = new URLSearchParams(location.search).get('show') === 'idle'
    ? [{ id: 'ollama||qwen2.5-coder:7b', provider: 'ollama', model: 'qwen2.5-coder:7b', idleMinutes: 12 }] : [];
  let undo = 0;

  // First-launch setup. ?show=setup: no Ollama yet; setup-installing: Ollama downloading (frozen at 35%);
  // setup-model: Ollama installed but no model. Started jobs run on a timer (about 6 s).
  const show = new URLSearchParams(location.search).get('show') ?? '';
  let ollama = show === 'setup' || show === 'setup-installing' ? { installed: false, running: false, models: [] as string[] }
    : show === 'setup-model' ? { installed: true, running: true, models: [] as string[] } : { ...HARDWARE.ollama };
  const newJob = (kind: 'install' | 'pull', total: number, extra: Partial<SetupJob> = {}): SetupJob => ({
    kind, phase: 'downloading', detail: '', done: 0, total, speed: 0, finished: false, ok: false, cancelled: false, error: '',
    startedAt: Date.now() / 1000, ...extra,
  });
  let job: SetupJob | null = show === 'setup-installing'
    ? newJob('install', 2_027_628_024, { done: 709_669_808, speed: 23_400_000, version: 'v0.40.21' }) : null;
  let jobStarted = 0;
  const advance = () => {
    if (!job || job.finished || !jobStarted) return job;
    const t = (Date.now() - jobStarted) / 1000;
    if (t < 4) Object.assign(job, { phase: 'downloading', done: Math.round(job.total * t / 4), speed: Math.round(job.total / 4) });
    else if (t < 5) Object.assign(job, { phase: job.kind === 'install' ? 'installing' : 'finishing', done: job.total, detail: job.kind === 'install' ? 'Installing Ollama…' : 'verifying sha256 digest' });
    else if (t < 6 && job.kind === 'install') Object.assign(job, { phase: 'starting', detail: 'Starting Ollama…' });
    else {
      Object.assign(job, { phase: 'done', finished: true, ok: true });
      if (job.kind === 'install') ollama = { installed: true, running: true, models: [] };
      else if (job.model) {
        ollama = { ...ollama, models: [...ollama.models, job.model] };
        Object.assign(settings, { provider: 'ollama', provider_name: 'Ollama (local)', model: job.model, local: true });
      }
    }
    return job;
  };
  return {
    get_version: () => delay('0.1.0', 10),
    get_status: () => delay({ provider: settings.provider, providerName: settings.provider_name, model: settings.model,
                              local: settings.local, online: true, configured: true, ready: true, message: 'Ready' }, 30),
    quit_app: () => delay(undefined),
    window_info: () => delay({ frameless: true, maximized: false, platform: 'win32' }, 5),
    window_minimize: () => delay(undefined),
    window_toggle_maximize: () => delay(true),
    window_set_bounds: () => delay(true, 5),
    window_close: () => delay(undefined),
    get_settings: () => delay({ ...settings }, 20),
    save_settings: (c: Record<string, unknown>) => {
      if (typeof c.provider === 'string') {
        const p = PROVIDERS.find((x) => x.id === c.provider)!;
        Object.assign(settings, { provider: p.id, provider_name: p.name, model: p.model, local: p.local });
      }
      if (typeof c.model === 'string' && (!c.for_provider || c.for_provider === settings.provider)) settings.model = c.model;
      if (typeof c.model === 'string' && c.for_provider) PROVIDERS.find((x) => x.id === c.for_provider)!.model = c.model;
      if (typeof c.api_key === 'string' && c.api_key && c.for_provider) {
        Object.assign(PROVIDERS.find((x) => x.id === c.for_provider)!, { hasKey: true, configured: true, keyHint: 'new…key1' });
      }
      for (const k of ['temperature', 'concurrency', 'context_tokens', 'analyze_only', 'skip_unchanged', 'theme', 'checks',
                       'unload_on_exit', 'idle_minutes'] as const) {
        if (k in c) (settings as unknown as Record<string, unknown>)[k] = c[k];
      }
      return delay({ success: true, settings: { ...settings } }, 40);
    },
    list_providers: () => delay(PROVIDERS.map((p) => ({ ...p })), 40),
    list_models: (id?: string) => delay({ success: true, models: PROVIDERS.find((p) => p.id === (id || settings.provider))?.suggestedModels ?? [] }, 200),
    test_provider: () => delay({ success: true, message: 'Connected · 12 models available', models: [] }, 500),
    hardware_info: () => delay({ ...HARDWARE, ollama }, 250),
    hardware_live: () => delay(mockLive(), 30),
    model_profile: () => delay(settings.local ? { ...PROFILE, model: settings.model }
      : { ...PROFILE, provider: settings.provider, model: settings.model, local: false, tier: 'cloud', context: 128000,
          trainedContext: null, maxOutput: 16000, chunkChars: 16000, replyFormat: 'json', parallel: settings.concurrency,
          paramsB: null, quant: '', sizeGB: null, freeGB: null }, 40),
    scan_local_models: (deep?: boolean) => delay({ ...LOCAL_SCAN, deep: !!deep, seconds: deep ? 41.7 : 1.2 }, deep ? 1500 : 300),
    start_local_runtime: () => delay({ success: true }, 600),
    import_local_model: (path: string) => {
      const m = LOCAL_SCAN.models.find((x) => x.path === path);
      if (m) Object.assign(m, { status: 'ready', model: m.name.toLowerCase().replace(/-(q\d\w*)$/i, ':$1'), baseUrl: 'http://localhost:11434/v1' });
      return delay({ success: true, model: m?.model ?? 'imported:latest' }, 1200);
    },
    add_model_folder: () => delay({ ...LOCAL_SCAN, searched: [...LOCAL_SCAN.searched, 'E:\\LLM'] }, 300),
    remove_model_folder: () => delay(LOCAL_SCAN, 200),
    clear_cache: () => delay(true),
    open_workspace: () => delay({ root: ROOT, name: 'shop-api', entries: tree(ROOT) }),
    list_dir: (path: string) => delay(tree(path), 40),
    read_file: (path: string) => delay(FILES[path] !== undefined
      ? { success: true, content: FILES[path], language: path.endsWith('.py') ? 'Python' : 'TypeScript' }
      : { success: false, error: 'Not found' }, 30),
    select_files: () => delay([`${ROOT}${sep}app.py`].map((p) => ({ name: 'app.py', path: p, size: 412, language: 'Python' }))),
    select_folder: () => delay(Object.keys(FILES).filter((p) => /\.(py|ts)$/.test(p))
      .map((p) => ({ name: p.split(sep).pop()!, path: p, size: FILES[p].length, language: p.endsWith('.py') ? 'Python' : 'TypeScript' }))),
    files_from_paths: (paths: string[]) => delay(paths.map((p) => ({ name: p.split(sep).pop()!, path: p, size: 100, language: 'Python' }))),
    start_analysis: (path: string) => {
      const code = FILES[path] ?? '';
      const fix = FIXES[path];
      if (!fix) {
        return delay({ success: true, errors: [], summary: 'No issues found.', warnings: [], chunks: 1, cached: false,
                       language: 'Python', code, fixed: code, hunks: [], analyzeOnly: false }, 900);
      }
      return delay({ ...fix.analysis, code, fixed: fix.fixed, hunks: HUNKS[path] }, 1400);
    },
    // ?mock=demo&show=idle: a local model left loaded and unused.
    idle_models: () => delay(idle, 10),
    unload_models: (ids: string[]) => {
      const unloaded = idle.filter((m) => ids.includes(m.id)).map((m) => m.model);
      idle = idle.filter((m) => !ids.includes(m.id));
      return delay({ success: true, unloaded }, 200);
    },
    keep_models: (ids: string[]) => { idle = idle.filter((m) => !ids.includes(m.id)); return delay(true, 10); },
    setup_info: () => delay({
      needed: show.startsWith('setup'), platform: 'win32', canInstall: true,
      installLocation: 'C:\\Users\\dev\\AppData\\Local\\Programs\\Ollama', ollama, lmstudio: false,
      accelerator: HARDWARE.accelerator?.label ?? '', recommendations: HARDWARE.recommendations, job: advance(),
    } satisfies SetupInfo, 150),
    setup_download_size: () => delay(2_027_628_024, 300),
    setup_install_ollama: () => {
      job = newJob('install', 2_027_628_024, { version: 'v0.40.21' });
      jobStarted = Date.now();
      return delay({ success: true, job }, 50);
    },
    setup_pull_model: (model: string) => {
      const size = HARDWARE.recommendations.find((r) => r.model === model)?.sizeGB ?? 2;
      job = newJob('pull', Math.round(size * 1e9), { model });
      jobStarted = Date.now();
      return delay({ success: true, job }, 50);
    },
    setup_job: () => delay(advance() ? { ...job! } : null, 20),
    setup_cancel: () => { if (job && !job.finished) Object.assign(job, { finished: true, cancelled: true, phase: 'cancelled', error: 'Cancelled' }); return delay(true, 20); },
    setup_complete: () => delay({ ...settings, setup_done: true }, 20),
    // ?mock=demo&show=loading: a model halfway through loading, as the debug run starts.
    model_load_status: () => delay(new URLSearchParams(location.search).get('show') === 'loading'
      ? { loading: [{ provider: 'ollama', model: 'qwen2.5-coder:7b', seconds: 3.4, sizeBytes: 4_683_087_332, progress: 0.42 }], last: null }
      : { loading: [], last: null }, 10),
    // The demo project's tests are allowed to run; ?mock=demo&show=permission asks instead.
    test_permission: () => delay({ folder: ROOT, hasTests: true, choice: settings.test_folders?.[ROOT] ?? '' }, 10),
    set_test_permission: (folder: string, choice: 'run' | 'check' | '') => {
      const folders = { ...settings.test_folders };
      if (choice) folders[folder] = choice; else delete folders[folder];
      settings.test_folders = folders;
      return delay({ success: true, settings: { ...settings } }, 20);
    },
    // The debug agent: steps appear over time (tests → review each file → repair), like the real one.
    start_debug_run: (paths: string[]) => {
      const runId = `run${++runCounter}`;
      runs[runId] = { started: Date.now(), paths };
      return delay({ success: true, runId, root: ROOT }, 30);
    },
    debug_run_status: (runId: string) => {
      const run = runs[runId];
      if (!run) return delay({ success: false, error: 'Unknown run.', done: true, steps: [] });
      const t = Date.now() - run.started;
      const steps: RunStep[] = [{
        id: 0, path: null, status: t < 400 ? 'running' : 'done',
        title: t < 400 ? 'Running the tests to see what fails now' : 'Tests before: 2 failed, 9 passed',
        detail: t < 400 ? '' : '✗ test_load_config_missing: FileNotFoundError\n✗ test_average_empty: ZeroDivisionError',
      }];
      run.paths.forEach((p, i) => {
        const at = 400 + i * 700;
        if (t < at) return;
        const done = t > at + 600;
        const fix = FIXES[p];
        const name = p.split(sep).pop()!;
        steps.push({
          id: steps.length, path: p, status: done ? 'done' : 'running',
          title: !done ? `Reviewing ${name}` : fix ? `${name}: ${fix.analysis.errors.length} issues, ${HUNKS[p].length} changes kept (tests checked)` : `${name}: 0 issues, 0 changes kept`,
          detail: done && fix ? 'Now passing: test_load_config_missing, test_average_empty' : '',
        });
      });
      if (t < 400 + run.paths.length * 700 + 200) return delay({ success: true, done: false, steps }, 15);
      delete runs[runId];
      const files = Object.fromEntries(run.paths.map((p) => [p, FIXES[p]
        ? { ...FIXES[p].analysis, code: FILES[p], fixed: FIXES[p].fixed, hunks: HUNKS[p] }
        : { success: true, errors: [], summary: 'No issues found.', warnings: [], chunks: 1, cached: false, language: 'Python',
            code: FILES[p] ?? '', fixed: FILES[p] ?? '', hunks: [], analyzeOnly: false }]));
      const tests: TestReport = {
        before: { summary: '2 failed, 9 passed', passed: 9, failed: ['tests/test_app.py::test_load_config_missing', 'tests/test_app.py::test_average_empty'] },
        after: { summary: '11 passed', passed: 11, failed: [] },
        fixed: ['tests/test_app.py::test_load_config_missing', 'tests/test_app.py::test_average_empty'], broken: [], runs: 3,
      };
      return delay({ success: true, done: true, steps, result: { files, tests } }, 15);
    },
    cancel_debug_run: () => delay(true),
    apply_fix: (path: string, ids: number[] | null) => {
      undo++;
      if (FIXES[path]) FILES[path] = FIXES[path].fixed;
      return delay({ success: true, applied: ids ? ids.length : 2, backupId: 'b1', undoCount: undo });
    },
    reject_fix: () => delay(true),
    undo_status: () => delay({ count: undo, latest: undo ? 'app.py' : '' }),
    revert_last: () => { undo = Math.max(0, undo - 1); return delay({ success: true, name: 'app.py', path: '', needsConfirm: false, undoCount: undo }); },
    ask_question: (_p: string, q: string) => delay({
      success: true,
      answer: `**${q.replace(/[?]$/, '')}**: \`open(path)\` returns a file handle that is never closed, so on Windows the file stays locked.\n\nUse a context manager:\n\`\`\`python\nwith open(path) as f:\n    return json.load(f)\n\`\`\``,
    }, 900),
    git_info: () => delay({ isRepo: true, name: 'shop-api', branch: 'main' }),
    git_changed_files: () => delay({ success: true, root: ROOT, files: [] }),
    git_commit_status: () => delay({ count: undo ? 1 : 0, repos: 1 }),
    commit_fixes: () => delay({ success: true, results: [{ repo: 'shop-api', success: true, branch: 'wolf-code/fixes-1', files: 1, switchedBack: true, returnedTo: 'main' }], skipped: [] }),
    save_report: () => delay(true),
  };
}
