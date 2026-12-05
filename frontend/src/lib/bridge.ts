// Typed calls into the Python ApiBridge (backend/bridge.py), exposed by pywebview as window.pywebview.api.
// tests/test_frontend_contract.py checks that every call('name') here exists in the bridge.
import type {
  AnalysisResult, ChatTurn, DebugRunStatus, Entry, FileInfo, GitInfo, Hardware, HardwareLive, LocalScan, ModelProfile,
  IdleModel, ModelLoadStatus, ProviderInfo, SetupInfo, SetupJob, Settings, Status, TestChoice, TestPermission, Workspace,
} from './types';

type Api = Record<string, (...args: unknown[]) => Promise<unknown>>;

declare global {
  interface Window {
    pywebview?: { api: Api };
    // Called by main.py (evaluate_js) when files are dropped on the window.
    handleFolderFiles?: (files: FileInfo[]) => void;
    showToast?: (message: string, kind?: string) => void;
  }
}

let ready: Promise<void> | null = null;
export let isMock = false;

/** Resolves when the Python bridge is available. In a plain browser (dev, tests) a mock is used. */
export function initBridge(): Promise<void> {
  if (ready) return ready;
  ready = new Promise<void>((resolve) => {
    const useMock = new URLSearchParams(location.search).has('mock');
    const done = () => resolve();
    if (window.pywebview?.api && !useMock) return done();
    if (useMock) {
      void installMock().then(done);
      return;
    }
    window.addEventListener('pywebviewready', done, { once: true });
    // Outside the desktop app (e.g. `npm run dev`), fall back to the mock after a moment.
    setTimeout(() => { if (!window.pywebview?.api) void installMock().then(done); }, 1500);
  });
  return ready;
}

async function installMock() {
  const { createMockApi } = await import('./mock');
  isMock = true;
  window.pywebview = { api: createMockApi() as unknown as Api };
}

function call<T>(name: string, ...args: unknown[]): Promise<T> {
  const api = window.pywebview?.api;
  if (!api || !api[name]) return Promise.reject(new Error(`Bridge method ${name} is not available`));
  return api[name](...args) as Promise<T>;
}

type Ok<T = object> = { success: boolean; error?: string } & Partial<T>;

export const bridge = {
  version: () => call<string>('get_version'),
  status: () => call<Status>('get_status'),
  quit: () => call<void>('quit_app'),

  // Custom title bar (frameless window on Windows)
  windowInfo: () => call<{ frameless: boolean; maximized: boolean; platform: string }>('window_info'),
  windowMinimize: () => call<void>('window_minimize'),
  windowToggleMaximize: () => call<boolean>('window_toggle_maximize'),
  windowSetBounds: (x: number, y: number, w: number, h: number) => call<boolean>('window_set_bounds', x, y, w, h),
  windowClose: () => call<void>('window_close'),

  settings: () => call<Settings>('get_settings'),
  saveSettings: (changes: Record<string, unknown>) => call<Ok<{ settings: Settings }>>('save_settings', changes),
  providers: () => call<ProviderInfo[]>('list_providers'),
  models: (providerId?: string) => call<{ success: boolean; models: string[]; error?: string }>('list_models', providerId),
  testProvider: (providerId: string) => call<Ok<{ message: string; models: string[] }>>('test_provider', providerId),
  hardware: (refresh = false) => call<Hardware>('hardware_info', refresh),
  hardwareLive: () => call<HardwareLive>('hardware_live'),
  modelProfile: () => call<ModelProfile>('model_profile'),
  scanLocalModels: (deep = false) => call<LocalScan>('scan_local_models', deep),
  startLocalRuntime: (name: 'ollama' | 'lmstudio') => call<Ok<object>>('start_local_runtime', name),
  importLocalModel: (path: string) => call<Ok<{ model: string }>>('import_local_model', path),
  addModelFolder: () => call<LocalScan | null>('add_model_folder'),
  removeModelFolder: (path: string) => call<LocalScan>('remove_model_folder', path),
  clearCache: () => call<boolean>('clear_cache'),

  openWorkspace: () => call<Workspace | null>('open_workspace'),
  listDir: (path: string) => call<Entry[]>('list_dir', path),
  readFile: (path: string) => call<Ok<{ content: string; language: string }>>('read_file', path),
  selectFiles: () => call<FileInfo[]>('select_files'),
  selectFolder: () => call<FileInfo[]>('select_folder'),
  filesFromPaths: (paths: string[]) => call<FileInfo[]>('files_from_paths', paths),

  analyze: (path: string, language = 'auto') => call<AnalysisResult>('start_analysis', path, language),
  idleModels: () => call<IdleModel[]>('idle_models'),
  modelLoadStatus: () => call<ModelLoadStatus>('model_load_status'),
  setupInfo: () => call<SetupInfo>('setup_info'),
  setupDownloadSize: () => call<number | null>('setup_download_size'),
  setupInstallOllama: () => call<Ok<{ job: SetupJob }>>('setup_install_ollama'),
  setupPullModel: (model: string, use = true) => call<Ok<{ job: SetupJob }>>('setup_pull_model', model, use),
  setupJob: () => call<SetupJob | null>('setup_job'),
  setupCancel: () => call<boolean>('setup_cancel'),
  setupComplete: () => call<Settings>('setup_complete'),
  unloadModels: (ids: string[]) => call<Ok<{ unloaded: string[] }>>('unload_models', ids),
  keepModels: (ids: string[]) => call<boolean>('keep_models', ids),
  testPermission: (paths: string[], root?: string) => call<TestPermission>('test_permission', paths, root ?? null),
  setTestPermission: (folder: string, choice: TestChoice | '') =>
    call<Ok<{ settings: Settings }>>('set_test_permission', folder, choice),
  startDebugRun: (paths: string[], root?: string) => call<Ok<{ runId: string; root: string }>>('start_debug_run', paths, root ?? null),
  debugRunStatus: (runId: string) => call<DebugRunStatus>('debug_run_status', runId),
  cancelDebugRun: (runId: string) => call<boolean>('cancel_debug_run', runId),
  applyFix: (path: string, hunkIds: number[] | null) =>
    call<Ok<{ applied: number; backupId: string; undoCount: number }>>('apply_fix', path, hunkIds),
  rejectFix: (path: string) => call<boolean>('reject_fix', path),
  undoStatus: () => call<{ count: number; latest: string }>('undo_status'),
  revertLast: (force = false) =>
    call<Ok<{ name: string; path: string; needsConfirm: boolean; undoCount: number }>>('revert_last', force),
  ask: (path: string, question: string, history: ChatTurn[]) =>
    call<Ok<{ answer: string }>>('ask_question', path, question, history),

  gitInfo: (path: string) => call<GitInfo>('git_info', path),
  gitChangedFiles: (path: string) => call<Ok<{ root: string; files: FileInfo[] }>>('git_changed_files', path),
  gitCommitStatus: () => call<{ count: number; repos: number }>('git_commit_status'),
  commitFixes: () => call<Ok<{
    results: { repo: string; success: boolean; branch?: string; files?: number; error?: string;
               switchedBack?: boolean; returnedTo?: string }[];
    skipped: string[];
  }>>('commit_fixes'),
  saveReport: (filename: string, content: string) => call<boolean>('save_report', filename, content),
};
