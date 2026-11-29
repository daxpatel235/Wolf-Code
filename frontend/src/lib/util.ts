export const basename = (p: string) => p.split(/[\\/]/).pop() || p;
export const dirname = (p: string) => p.replace(/[\\/][^\\/]*$/, '');

export function relPath(path: string, root?: string | null) {
  if (root && path.toLowerCase().startsWith(root.toLowerCase())) return path.slice(root.length + 1) || basename(path);
  return path;
}

// Colors for file-type dots in the explorer and tabs.
const LANG_COLOR: Record<string, string> = {
  py: '#4e8ff5', js: '#e8c547', jsx: '#5ec8e5', ts: '#3d8bfd', tsx: '#5ec8e5', java: '#e76f51', c: '#7a8ca8',
  cpp: '#6f8fd8', go: '#4fc8d8', rs: '#d9825b', php: '#8f8fd8', rb: '#e0525c', swift: '#f08a4b', kt: '#a37cf0',
  json: '#c9a227', md: '#8a8f9c', html: '#e8734a', css: '#5a8fe8',
};
export function fileColor(name: string) {
  return LANG_COLOR[name.split('.').pop()?.toLowerCase() ?? ''] ?? 'var(--fg-3)';
}

export function formatBytes(bytes: number) {
  if (!bytes) return '0 B';
  const k = 1024;
  const i = Math.min(3, Math.floor(Math.log(bytes) / Math.log(k)));
  return `${parseFloat((bytes / k ** i).toFixed(1))} ${['B', 'KB', 'MB', 'GB'][i]}`;
}

export const isMac = typeof navigator !== 'undefined' && /Mac/.test(navigator.platform);
export const mod = isMac ? '⌘' : 'Ctrl';

export function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

export const escapeHtml = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);
