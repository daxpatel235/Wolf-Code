// Monaco (the VS Code editor) is bundled with the app, so the editor and diff view work offline.
// monaco-entry is a slim build: all editor features, syntax highlighting for common languages,
// and none of the multi-MB language-server workers.
import * as monaco from './monaco-entry';
import EditorWorker from 'monaco-esm/editor/editor.worker.js?worker';
import { loader } from '@monaco-editor/react';

self.MonacoEnvironment = { getWorker: () => new EditorWorker() };
loader.config({ monaco });

function css(name: string, fallback: string) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

let defined = false;
export function defineThemes() {
  if (defined) return;
  defined = true;
  monaco.editor.defineTheme('wolf-dark', {
    base: 'vs-dark',
    inherit: true,
    rules: [
      { token: 'comment', foreground: '6b7080', fontStyle: 'italic' },
      { token: 'keyword', foreground: 'b4a9ff' },
      { token: 'string', foreground: '8fd9b3' },
      { token: 'number', foreground: 'f2b97c' },
      { token: 'type', foreground: '7cc4ff' },
    ],
    colors: {
      'editor.background': '#0b0c10',
      'editor.foreground': '#e6e7eb',
      'editorLineNumber.foreground': '#3c4150',
      'editorLineNumber.activeForeground': '#a3a8b5',
      'editor.lineHighlightBackground': '#14161c',
      'editor.lineHighlightBorder': '#00000000',
      'editor.selectionBackground': '#7a6ff040',
      'editorCursor.foreground': '#8f86f5',
      'editorIndentGuide.background1': '#1c1f27',
      'editorGutter.background': '#0b0c10',
      'editorWidget.background': '#15171d',
      'editorWidget.border': '#2a2e39',
      'scrollbarSlider.background': '#2a2e3980',
      // Diff: removed = red (left, old code), inserted = green (right, new code)
      'diffEditor.removedTextBackground': '#f0525c38',
      'diffEditor.insertedTextBackground': '#3ecf8e30',
      'diffEditor.removedLineBackground': '#f0525c1c',
      'diffEditor.insertedLineBackground': '#3ecf8e17',
      'diffEditorGutter.removedLineBackground': '#f0525c26',
      'diffEditorGutter.insertedLineBackground': '#3ecf8e22',
      'diffEditor.diagonalFill': '#1c1f2780',
      'diffEditor.border': '#1e2129',
    },
  });
  monaco.editor.defineTheme('wolf-light', {
    base: 'vs',
    inherit: true,
    rules: [
      { token: 'comment', foreground: '8a8f9c', fontStyle: 'italic' },
      { token: 'keyword', foreground: '5546e0' },
      { token: 'string', foreground: '17804f' },
      { token: 'number', foreground: 'b3570b' },
    ],
    colors: {
      'editor.background': '#ffffff',
      'editorLineNumber.foreground': '#b8bcc6',
      'editorLineNumber.activeForeground': '#4f5461',
      'editor.lineHighlightBackground': '#f4f5f8',
      'editor.lineHighlightBorder': '#00000000',
      'editor.selectionBackground': '#6457e830',
      'diffEditor.removedTextBackground': '#d6334333',
      'diffEditor.insertedTextBackground': '#158f5a2e',
      'diffEditor.removedLineBackground': '#d6334314',
      'diffEditor.insertedLineBackground': '#158f5a12',
      'diffEditor.diagonalFill': '#e6e7ec80',
    },
  });
}

export function monacoTheme(theme: 'dark' | 'light') {
  defineThemes();
  return theme === 'light' ? 'wolf-light' : 'wolf-dark';
}

const EXT_LANG: Record<string, string> = {
  py: 'python', js: 'javascript', jsx: 'javascript', ts: 'typescript', tsx: 'typescript', java: 'java',
  c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', hpp: 'cpp', go: 'go', rs: 'rust', php: 'php', rb: 'ruby',
  swift: 'swift', kt: 'kotlin', json: 'json', md: 'markdown', html: 'html', css: 'css', yml: 'yaml',
  yaml: 'yaml', toml: 'ini', sh: 'shell', ps1: 'powershell', sql: 'sql', xml: 'xml', txt: 'plaintext',
};

export function languageFor(path: string) {
  const ext = path.split('.').pop()?.toLowerCase() ?? '';
  return EXT_LANG[ext] ?? 'plaintext';
}

export const editorFont = () => css('--font-mono', 'Consolas');

export { monaco };
