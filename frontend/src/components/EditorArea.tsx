import { useEffect, useRef, useState } from 'react';
import clsx from 'clsx';
import Editor, { DiffEditor, type OnMount } from '@monaco-editor/react';
import { Bug, Check, File, GitCompareArrows, X } from 'lucide-react';
import { acceptFix, closeTab, debugFiles, openDiff, rejectFix, toggleHunk, useStore, type Tab } from '../store';
import { languageFor, monaco, monacoTheme } from '../lib/monaco';
import { basename, fileColor, mod, plural, relPath } from '../lib/util';
import { Badge, Button, Spinner } from './ui';
import { Welcome } from './Welcome';
import { Logo } from './Logo';

const EDITOR_OPTIONS = {
  fontSize: 13,
  lineHeight: 20,
  fontFamily: '"Cascadia Code", "JetBrains Mono", Consolas, ui-monospace, monospace',
  fontLigatures: true,
  minimap: { enabled: false },
  scrollBeyondLastLine: false,
  renderLineHighlight: 'line' as const,
  smoothScrolling: true,
  padding: { top: 10 },
  scrollbar: { verticalScrollbarSize: 10, horizontalScrollbarSize: 10 },
  overviewRulerBorder: false,
  guides: { indentation: true },
  automaticLayout: true,
};

export function EditorArea() {
  const tabs = useStore((s) => s.tabs);
  const activeTab = useStore((s) => s.activeTab);
  const tab = tabs.find((t) => t.id === activeTab) ?? tabs[0];
  return (
    <div className="flex h-full min-w-0 flex-col bg-bg">
      <TabBar tabs={tabs} active={tab.id} />
      <div className="relative min-h-0 flex-1">
        {tab.kind === 'welcome' && <Welcome />}
        {tab.kind === 'file' && tab.path && <FileEditor path={tab.path} />}
        {tab.kind === 'diff' && tab.path && <DiffReview path={tab.path} />}
      </div>
    </div>
  );
}

function TabBar({ tabs, active }: { tabs: Tab[]; active: string }) {
  const analyses = useStore((s) => s.analyses);
  return (
    <div className="flex h-[35px] shrink-0 items-stretch overflow-x-auto border-b border-line bg-bg-2">
      {tabs.map((t) => {
        const name = t.kind === 'welcome' ? 'Welcome' : basename(t.path!);
        const a = t.path ? analyses[t.path] : undefined;
        const isActive = t.id === active;
        return (
          <div
            key={t.id}
            onMouseDown={(e) => { if (e.button === 1) closeTab(t.id); }}
            onClick={() => useStore.setState({ activeTab: t.id })}
            className={clsx(
              'group relative flex min-w-0 max-w-[220px] cursor-pointer items-center gap-1.5 border-r border-line pl-3 pr-1.5 text-[12.5px]',
              isActive ? 'bg-bg text-fg' : 'text-fg-3 hover:text-fg-2',
            )}
            title={t.path}
          >
            {isActive && <span className="absolute inset-x-0 top-0 h-px bg-accent" />}
            {t.kind === 'diff' ? <GitCompareArrows size={14} className="shrink-0 text-accent" />
              : t.kind === 'welcome' ? <Logo size={15} />
              : <File size={14} className="shrink-0" style={{ color: fileColor(name) }} />}
            <span className="truncate">{name}</span>
            {t.kind === 'diff' && <span className="text-[11px] text-fg-3">review</span>}
            {a?.status === 'running' && <Spinner size={11} />}
            <button
              onClick={(e) => { e.stopPropagation(); closeTab(t.id); }}
              className={clsx('ml-0.5 flex h-5 w-5 items-center justify-center rounded hover:bg-bg-4', isActive ? 'opacity-100' : 'opacity-0 group-hover:opacity-100')}
              title={`Close (${mod}+W)`}
            >
              <X size={13} />
            </button>
          </div>
        );
      })}
    </div>
  );
}

function FileEditor({ path }: { path: string }) {
  const file = useStore((s) => s.files[path]);
  const analysis = useStore((s) => s.analyses[path]);
  const theme = useStore((s) => s.resolvedTheme);
  const reveal = useStore((s) => s.reveal);
  const root = useStore((s) => s.workspace?.root);
  const running = useStore((s) => !!s.running);
  const editorRef = useRef<Parameters<OnMount>[0] | null>(null);
  const lensRef = useRef<ReturnType<Parameters<OnMount>[0]['createDecorationsCollection']> | null>(null);
  const [mounted, setMounted] = useState(0);

  // Show reported issues like an IDE: squiggles with hover messages, plus an "error lens"
  // (tinted line, gutter dot, and the issue name at the end of the line).
  useEffect(() => {
    const editor = editorRef.current;
    const model = editor?.getModel();
    if (!editor || !model) return;
    const issues = (analysis?.status === 'done' ? analysis.result?.errors ?? [] : [])
      .filter((i) => i.line > 0 && i.line <= model.getLineCount());
    monaco.editor.setModelMarkers(model, 'wolf', issues.map((i) => ({
      startLineNumber: i.line, endLineNumber: i.line,
      startColumn: model.getLineFirstNonWhitespaceColumn(i.line) || 1, endColumn: model.getLineMaxColumn(i.line),
      message: `${i.type}: ${i.description}\nFix: ${i.fix}`,
      severity: i.severity === 'high' ? monaco.MarkerSeverity.Error : i.severity === 'medium' ? monaco.MarkerSeverity.Warning : monaco.MarkerSeverity.Info,
      source: 'Wolf Code',
    })));
    lensRef.current?.clear();
    lensRef.current = editor.createDecorationsCollection(issues.map((i) => ({
      range: new monaco.Range(i.line, 1, i.line, model.getLineMaxColumn(i.line)),
      options: {
        isWholeLine: true,
        className: `wolf-line-${i.severity}`,
        glyphMarginClassName: `wolf-glyph-${i.severity}`,
        glyphMarginHoverMessage: { value: `**${i.type}**: ${i.description}` },
        after: { content: `    ${i.type}`, inlineClassName: `wolf-lens-${i.severity}` },
      },
    })));
  }, [analysis, file?.content, mounted]);

  useEffect(() => {
    if (reveal?.path === path && editorRef.current) {
      editorRef.current.revealLineInCenter(reveal.line);
      editorRef.current.setPosition({ lineNumber: reveal.line, column: 1 });
      editorRef.current.focus();
    }
  }, [reveal, path, mounted]);

  if (file?.error) return <div className="p-6 text-fg-2">{file.error}</div>;
  if (file?.content === undefined) return <div className="flex h-full items-center justify-center text-fg-3"><Spinner /></div>;

  const hasFix = analysis?.status === 'done' && (analysis.result?.hunks.length ?? 0) > 0;
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-[30px] shrink-0 items-center gap-2 border-b border-line px-3 text-[12px] text-fg-3">
        <span className="truncate">{relPath(path, root).split(/[\\/]/).join('  ›  ')}</span>
        <div className="flex-1" />
        {analysis?.status === 'done' && (
          <span className="text-fg-2">{analysis.result?.errors.length ? plural(analysis.result.errors.length, 'issue') : 'No issues'}</span>
        )}
        {hasFix && <Button size="sm" variant="secondary" icon={<GitCompareArrows size={13} />} onClick={() => openDiff(path)}>Review changes</Button>}
        <Button size="sm" variant="ghost" icon={analysis?.status === 'running' ? <Spinner size={11} /> : <Bug size={13} />} disabled={running} onClick={() => debugFiles([path])}>
          Debug <kbd className="ml-1">{mod} ↵</kbd>
        </Button>
      </div>
      <div className="min-h-0 flex-1">
        <Editor
          path={path}
          value={file.content}
          language={languageFor(path)}
          theme={monacoTheme(theme)}
          options={{ ...EDITOR_OPTIONS, readOnly: true, domReadOnly: true, glyphMargin: true }}
          onMount={(editor) => {
            editorRef.current = editor;
            editor.onDidChangeCursorPosition((e) => useStore.setState({ cursor: { line: e.position.lineNumber, col: e.position.column } }));
            setMounted((n) => n + 1); // the model exists now: add markers / reveal the line
          }}
          loading={<Spinner />}
        />
      </div>
    </div>
  );
}

function DiffReview({ path }: { path: string }) {
  const analysis = useStore((s) => s.analyses[path]);
  const theme = useStore((s) => s.resolvedTheme);
  const root = useStore((s) => s.workspace?.root);
  const result = analysis?.result;
  if (!result) return <div className="p-6 text-fg-3">No pending changes for {basename(path)}.</div>;

  const pending = analysis.status === 'done';
  const added = result.hunks.reduce((n, h) => n + h.added.length, 0);
  const removed = result.hunks.reduce((n, h) => n + h.removed.length, 0);
  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-line px-3 py-2">
        <GitCompareArrows size={15} className="text-accent" />
        <div className="min-w-0">
          <div className="truncate text-[13px] font-medium">{relPath(path, root)}</div>
          <div className="text-[11.5px] text-fg-3">
            {plural(result.errors.length, 'issue')} · {plural(result.hunks.length, 'change')} ·{' '}
            <span className="text-green">+{added}</span> <span className="text-red">−{removed}</span>
            {pending && <span className="text-amber"> · not saved yet</span>}
          </div>
        </div>
        <div className="flex-1" />
        {pending && !result.analyzeOnly && (
          <div className="flex items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => rejectFix(path)} icon={<X size={13} />}>Reject</Button>
            {result.hunks.length > 1 && (
              <Button size="sm" onClick={() => acceptFix(path, false)}>Accept {analysis.selected.length} selected</Button>
            )}
            <Button size="sm" variant="primary" onClick={() => acceptFix(path, true)} icon={<Check size={13} />}>
              Accept {result.hunks.length > 1 ? 'all' : 'change'}
            </Button>
          </div>
        )}
        {result.analyzeOnly && <Badge tone="amber">Analyze-only mode: fixes can't be applied</Badge>}
        {analysis.status === 'applied' && <Badge tone="green">Applied</Badge>}
        {analysis.status === 'rejected' && <Badge>Rejected</Badge>}
      </div>

      {result.hunks.length > 1 && pending && (
        <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5 text-[12px]">
          <span className="mr-1 text-fg-3">Changes</span>
          {result.hunks.map((h, i) => {
            const on = analysis.selected.includes(h.id);
            return (
              <button key={h.id} onClick={() => toggleHunk(path, h.id)}
                className={clsx('flex h-6 items-center gap-1.5 rounded-md border px-2', on ? 'border-accent/50 bg-accent-soft text-fg' : 'border-line-2 text-fg-3 line-through')}>
                <span className={clsx('flex h-3 w-3 items-center justify-center rounded-[3px] border', on ? 'border-accent bg-accent' : 'border-fg-3')}>
                  {on && <Check size={9} strokeWidth={3} className="text-on-accent" />}
                </span>
                #{i + 1} · line {h.oldStart}
                <span className="text-green">+{h.added.length}</span><span className="text-red">−{h.removed.length}</span>
              </button>
            );
          })}
        </div>
      )}

      <div className="flex shrink-0 border-b border-line text-[11px] font-medium uppercase tracking-wider text-fg-3">
        <div className="flex flex-1 items-center gap-1.5 px-3 py-1"><span className="h-2 w-2 rounded-sm bg-red/70" />Current code</div>
        <div className="flex flex-1 items-center gap-1.5 border-l border-line px-3 py-1"><span className="h-2 w-2 rounded-sm bg-green/70" />Proposed fix</div>
      </div>
      <div className="min-h-0 flex-1">
        <DiffEditor
          original={result.code}
          modified={result.fixed}
          language={languageFor(path)}
          theme={monacoTheme(theme)}
          originalModelPath={`${path}.orig`}
          modifiedModelPath={`${path}.fixed`}
          options={{
            ...EDITOR_OPTIONS,
            readOnly: true,
            originalEditable: false,
            renderSideBySide: true,
            useInlineViewWhenSpaceIsLimited: false,
            renderOverviewRuler: false,
            ignoreTrimWhitespace: false,
            renderIndicators: true,
            enableSplitViewResizing: true,
            hideUnchangedRegions: { enabled: true, contextLineCount: 4, minimumLineCount: 6, revealLineCount: 10 },
          }}
          loading={<Spinner />}
        />
      </div>
    </div>
  );
}
