import { useState } from 'react';
import clsx from 'clsx';
import {
  Bug, ChevronDown, ChevronRight, Cpu, File, Files, FilePlus, FolderOpen, FolderPlus, GitBranch,
  GitCommitHorizontal, Play, Plus, RotateCcw, Settings, Trash2, X,
} from 'lucide-react';
import {
  addFiles, addFolderToQueue, addToQueue, clearQueue, closeWorkspace, commitFixes, debugFiles, debugWorkspace,
  loadChangedFiles, openFile, openWorkspace, removeFromQueue, revertLast, toggle, toggleDir, useStore,
} from '../store';
import { Button, IconButton, SectionLabel } from './ui';
import { fileColor, formatBytes, mod, plural } from '../lib/util';
import type { Entry } from '../lib/types';

export function ActivityBar() {
  const view = useStore((s) => s.view);
  const sidebar = useStore((s) => s.sidebar);
  const queueCount = useStore((s) => s.queue.length);
  const item = (key: 'explorer' | 'scm', label: string, Icon: typeof Files, badge?: number) => (
    <button
      title={label}
      onClick={() => toggle.view(key)}
      className={clsx(
        'relative flex h-11 w-full items-center justify-center text-fg-3 transition-colors hover:text-fg',
        sidebar && view === key && 'text-fg before:absolute before:left-0 before:top-2.5 before:bottom-2.5 before:w-[2px] before:rounded-r before:bg-accent',
      )}
    >
      <Icon size={20} strokeWidth={1.6} />
      {!!badge && <span className="absolute right-2 top-2 min-w-[15px] rounded-full bg-accent px-1 text-center text-[9.5px] font-semibold leading-[15px] text-on-accent">{badge}</span>}
    </button>
  );
  return (
    <nav className="flex w-11 shrink-0 flex-col items-center border-r border-line bg-bg-2">
      {item('explorer', `Explorer (${mod}+Shift+E)`, Files, queueCount)}
      {item('scm', `Source control (${mod}+Shift+G)`, GitBranch)}
      <div className="flex-1" />
      <button title="Local models & GPU" onClick={() => toggle.settings('local')} className="flex h-11 w-full items-center justify-center text-fg-3 hover:text-fg">
        <Cpu size={19} strokeWidth={1.6} />
      </button>
      <button title={`Settings (${mod}+,)`} onClick={() => toggle.settings('models')} className="mb-1 flex h-11 w-full items-center justify-center text-fg-3 hover:text-fg">
        <Settings size={19} strokeWidth={1.6} />
      </button>
    </nav>
  );
}

export function Sidebar() {
  const view = useStore((s) => s.view);
  return (
    <aside className="flex h-full w-full flex-col overflow-hidden bg-bg-2">
      {view === 'explorer' ? <Explorer /> : <SourceControl />}
    </aside>
  );
}

function Pane({ title, actions, children, defaultOpen = true, grow }: {
  title: string; actions?: React.ReactNode; children: React.ReactNode; defaultOpen?: boolean; grow?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className={clsx('flex min-h-0 flex-col border-t border-line first:border-t-0', open && grow && 'flex-1')}>
      <div className="group flex h-[26px] shrink-0 items-center pr-1.5">
        <button onClick={() => setOpen(!open)} className="flex h-full flex-1 items-center gap-0.5 pl-1 text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-2">
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          {title}
        </button>
        <div className="flex gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">{actions}</div>
      </div>
      {open && <div className={clsx('min-h-0 overflow-auto pb-1', grow && 'flex-1')}>{children}</div>}
    </section>
  );
}

function Explorer() {
  const workspace = useStore((s) => s.workspace);
  const tree = useStore((s) => s.tree);
  const queue = useStore((s) => s.queue);
  const running = useStore((s) => s.running);

  return (
    <>
      <SectionLabel right={<IconButton label="Close folder" onClick={closeWorkspace} className={clsx(!workspace && 'hidden')}><X size={14} /></IconButton>}>
        Explorer
      </SectionLabel>
      <div className="flex min-h-0 flex-1 flex-col">
        <Pane
          title={workspace?.name ?? 'No folder open'}
          grow
          actions={workspace && (
            <>
              <IconButton label="Debug every code file in this folder" onClick={debugWorkspace}><Bug size={14} /></IconButton>
              <IconButton label="Open another folder" onClick={openWorkspace}><FolderOpen size={14} /></IconButton>
            </>
          )}
        >
          {workspace ? (
            <div className="selectable-none">
              {(tree[workspace.root] ?? []).map((e) => <TreeNode key={e.path} entry={e} depth={0} />)}
            </div>
          ) : (
            <div className="space-y-3 px-4 py-3 text-[12.5px] text-fg-2">
              <p>Open a project folder to browse its files and let the agent debug them.</p>
              <Button variant="primary" className="w-full" onClick={openWorkspace} icon={<FolderOpen size={14} />}>Open folder</Button>
              <p className="text-fg-3">Or add single files to the queue below.</p>
            </div>
          )}
        </Pane>

        <Pane
          title={`Queue${queue.length ? ` · ${queue.length}` : ''}`}
          actions={
            <>
              <IconButton label={`Add files (${mod}+O)`} onClick={addFiles}><FilePlus size={14} /></IconButton>
              <IconButton label="Add a folder's code files" onClick={addFolderToQueue}><FolderPlus size={14} /></IconButton>
              <IconButton label="Clear queue" onClick={clearQueue}><Trash2 size={14} /></IconButton>
            </>
          }
        >
          {queue.length === 0 ? (
            <button
              onClick={addFiles}
              className="mx-3 my-1 flex w-[calc(100%-24px)] flex-col items-center gap-1 rounded-md border border-dashed border-line-2 py-3 text-[12px] text-fg-3 hover:border-fg-3 hover:text-fg-2"
            >
              <Plus size={15} />
              Drop files or folders, or browse
            </button>
          ) : (
            <>
              {queue.map((f) => (
                <div key={f.path} className="group flex h-[24px] items-center gap-2 pl-4 pr-1.5 hover:bg-bg-3" title={f.path}>
                  <button className="flex min-w-0 flex-1 items-center gap-2" onClick={() => openFile(f.path)}>
                    <File size={14} style={{ color: fileColor(f.name) }} className="shrink-0" />
                    <span className="truncate text-[12.5px]">{f.name}</span>
                    <span className="shrink-0 text-[11px] text-fg-3">{formatBytes(f.size)}</span>
                  </button>
                  <IconButton label="Remove" className="opacity-0 group-hover:opacity-100" onClick={() => removeFromQueue(f.path)}><X size={13} /></IconButton>
                </div>
              ))}
              <div className="px-3 pt-2">
                <Button variant="primary" size="sm" className="w-full" disabled={!!running} icon={<Play size={12} fill="currentColor" />}
                  onClick={() => debugFiles(queue.map((f) => f.path))}>
                  Debug {plural(queue.length, 'file')}
                </Button>
              </div>
            </>
          )}
        </Pane>
      </div>
    </>
  );
}

function TreeNode({ entry, depth }: { entry: Entry; depth: number }) {
  const expanded = useStore((s) => !!s.expanded[entry.path]);
  const children = useStore((s) => s.tree[entry.path]);
  const active = useStore((s) => s.tabs.find((t) => t.id === s.activeTab)?.path === entry.path);
  const analysis = useStore((s) => s.analyses[entry.path]);
  const pad = 8 + depth * 12;

  if (entry.isDir) {
    return (
      <>
        <button onClick={() => toggleDir(entry.path)} className="flex h-[22px] w-full items-center gap-1 pr-2 text-left text-[12.5px] text-fg hover:bg-bg-3" style={{ paddingLeft: pad }}>
          {expanded ? <ChevronDown size={14} className="shrink-0 text-fg-3" /> : <ChevronRight size={14} className="shrink-0 text-fg-3" />}
          <span className="truncate">{entry.name}</span>
        </button>
        {expanded && children?.map((c) => <TreeNode key={c.path} entry={c} depth={depth + 1} />)}
      </>
    );
  }

  const issues = analysis?.result?.errors.length ?? 0;
  const high = analysis?.result?.errors.some((e) => e.severity === 'high');
  return (
    <div
      className={clsx('group flex h-[22px] items-center gap-1.5 pr-1.5 text-[12.5px] hover:bg-bg-3', active && 'bg-accent-soft hover:bg-accent-soft')}
      style={{ paddingLeft: pad + 15 }}
    >
      <button className="flex min-w-0 flex-1 items-center gap-1.5 text-left" onClick={() => openFile(entry.path)} title={entry.path}>
        <File size={14} className="shrink-0" style={{ color: fileColor(entry.name) }} />
        <span className={clsx('truncate', !entry.supported && 'text-fg-2', analysis?.status === 'applied' && 'text-green', issues > 0 && analysis?.status === 'done' && (high ? 'text-red' : 'text-amber'))}>
          {entry.name}
        </span>
      </button>
      {analysis?.status === 'running' && <span className="pulse h-1.5 w-1.5 rounded-full bg-accent" />}
      {issues > 0 && analysis?.status === 'done' && <span className={clsx('text-[11px] font-medium', high ? 'text-red' : 'text-amber')}>{issues}</span>}
      {entry.supported && (
        <IconButton label="Add to queue" className="h-5 w-5 opacity-0 group-hover:opacity-100"
          onClick={() => addToQueue([{ name: entry.name, path: entry.path, size: 0, language: entry.language ?? '' }])}>
          <Plus size={13} />
        </IconButton>
      )}
    </div>
  );
}

function SourceControl() {
  const git = useStore((s) => s.git);
  const undoCount = useStore((s) => s.undoCount);
  const commitCount = useStore((s) => s.commitCount);
  return (
    <>
      <SectionLabel>Source control</SectionLabel>
      <div className="space-y-4 px-3 py-1 text-[12.5px]">
        {git ? (
          <div className="flex items-center gap-2 rounded-md border border-line bg-bg-3/50 px-2.5 py-2">
            <GitBranch size={14} className="text-fg-3" />
            <span className="font-medium">{git.name}</span>
            <span className="text-fg-3">on {git.branch}</span>
          </div>
        ) : (
          <p className="text-fg-3">Open a folder that is a git repository to use these features.</p>
        )}
        <div className="space-y-1.5">
          <Button className="w-full justify-start" disabled={!git} onClick={loadChangedFiles} icon={<Files size={14} />}>Queue changed files only</Button>
          <Button className="w-full justify-start" disabled={!commitCount} onClick={commitFixes} icon={<GitCommitHorizontal size={14} />}>
            Commit fixes to a new branch{commitCount ? ` (${commitCount})` : ''}
          </Button>
          <Button className="w-full justify-start" disabled={!undoCount} onClick={revertLast} icon={<RotateCcw size={14} />}>
            Revert last fix{undoCount ? ` (${undoCount} saved)` : ''}
          </Button>
        </div>
        <p className="text-[11.5px] leading-relaxed text-fg-3">
          Every fix is backed up before it is written. Commits go to a separate <code className="font-mono">wolf-code/fixes-…</code> branch, and your own branch is left as it is.
        </p>
      </div>
    </>
  );
}
