import { useEffect, useRef, useState } from 'react';
import clsx from 'clsx';
import {
  ArrowUp, Bug, Check, CircleCheck, CircleX, FileCode, GitCompareArrows, Info, MessageSquarePlus, ShieldAlert, ShieldCheck,
  Square, X,
} from 'lucide-react';
import {
  acceptFix, activePath, answerTestPermission, askAgent, debugActive, debugWorkspace, newSession, openDiff, openFile,
  rejectFix, stopDebug, useStore, type AgentItem,
} from '../store';
import { basename, mod, plural } from '../lib/util';
import { Badge, Button, IconButton, SeverityIcon, Spinner } from './ui';
import { Markdown } from './Markdown';
import { ModelPicker } from './TitleBar';

export function AgentPanel() {
  const agent = useStore((s) => s.agent);
  const running = useStore((s) => s.running);
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: 'smooth' });
  }, [agent.length, running?.done]);

  return (
    <aside className="flex h-full w-full flex-col bg-bg-2">
      <div className="flex h-[35px] shrink-0 items-center gap-2 border-b border-line pl-3 pr-1.5">
        <span className="text-[11px] font-semibold uppercase tracking-[0.06em] text-fg-2">Agent</span>
        {running && (
          <span className="flex items-center gap-1.5 text-[11.5px] text-fg-3">
            <Spinner size={11} /> {running.done}/{running.total}
          </span>
        )}
        <div className="flex-1" />
        {running && <Button size="sm" variant="ghost" icon={<Square size={11} />} onClick={stopDebug}>Stop</Button>}
        <IconButton label="New session" onClick={newSession}><MessageSquarePlus size={15} /></IconButton>
      </div>
      {running && (
        <div className="h-[2px] shrink-0 bg-bg-3">
          <div className="h-full bg-accent transition-all" style={{ width: `${(running.done / running.total) * 100}%` }} />
        </div>
      )}

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-3 py-3">
        {agent.length === 0 ? <EmptyAgent /> : (
          <div className="space-y-2.5">
            {agent.map((item) => <AgentRow key={item.id} item={item} />)}
          </div>
        )}
      </div>
      <Composer />
    </aside>
  );
}

function EmptyAgent() {
  const workspace = useStore((s) => s.workspace);
  const suggestions = [
    { label: 'Debug the open file', run: debugActive },
    ...(workspace ? [{ label: `Debug every file in ${workspace.name}`, run: debugWorkspace }] : []),
    { label: 'Why is this line a bug?', run: () => document.getElementById('agent-input')?.focus() },
  ];
  return (
    <div className="flex h-full flex-col justify-end pb-2">
      <div className="mb-4 space-y-1.5 text-[12.5px] text-fg-2">
        <p className="text-[13px] font-medium text-fg">What should I debug?</p>
        <p>I read your code, report bugs, security and performance problems, and propose fixes. You review each change before anything is saved.</p>
      </div>
      <div className="space-y-1">
        {suggestions.map((s) => (
          <button key={s.label} onClick={() => void s.run()} className="block w-full rounded-md border border-line px-2.5 py-1.5 text-left text-[12.5px] text-fg-2 hover:border-line-2 hover:bg-bg-3 hover:text-fg">
            {s.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function AgentRow({ item }: { item: AgentItem }) {
  switch (item.kind) {
    case 'user':
      return (
        <div className="rise ml-6 rounded-lg bg-bg-4 px-3 py-2 text-[12.5px] selectable">
          {item.text}
          {item.file && <div className="mt-1 flex items-center gap-1 text-[11px] text-fg-3"><FileCode size={11} />{item.file}</div>}
        </div>
      );
    case 'assistant':
      return <div className="rise text-[12.5px] leading-relaxed text-fg"><Markdown text={item.text} /></div>;
    case 'thinking':
      return <div className="flex items-center gap-2 text-[12px] text-fg-3"><Spinner size={11} /> Thinking…</div>;
    case 'step':
      return <Step item={item} />;
    case 'fix':
      return <FixCard path={item.path} />;
    case 'permission':
      return <PermissionCard item={item} />;
  }
}

function PermissionCard({ item }: { item: Extract<AgentItem, { kind: 'permission' }> }) {
  if (item.answer) {
    return (
      <div className="rise flex gap-2 text-[12.5px]">
        <span className="mt-[3px] flex w-3.5 shrink-0 justify-center"><ShieldCheck size={13} className="text-fg-3" /></span>
        <span className="text-fg-2">
          {item.answer === 'run' ? 'Tests allowed to run' : 'Checking without running code'} in {basename(item.folder)}
          <span className="text-fg-3"> · change it in Settings → Analysis</span>
        </span>
      </div>
    );
  }
  return (
    <div className="rise rounded-lg border border-amber/40 bg-bg px-3 py-2.5 text-[12.5px]">
      <div className="flex items-center gap-1.5 font-medium"><ShieldAlert size={14} className="text-amber" />Run this project's tests?</div>
      <p className="mt-1 text-fg-2">
        <span className="font-mono text-[11.5px]" title={item.folder}>{basename(item.folder)}</span> has tests. Running them
        checks every fix, but it also runs the project's code and the model's fixes on this computer, with your permissions.
        Only run code you trust.
      </p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        <Button size="sm" variant="primary" onClick={() => answerTestPermission(item.id, 'run')}>Run tests</Button>
        <Button size="sm" onClick={() => answerTestPermission(item.id, 'check')}>Check without running</Button>
      </div>
      <p className="mt-1.5 text-[11px] text-fg-3">Wolf Code remembers this for the folder.</p>
    </div>
  );
}

function Step({ item }: { item: Extract<AgentItem, { kind: 'step' }> }) {
  const icon = {
    running: <Spinner size={12} />,
    done: <CircleCheck size={13} className="text-green" />,
    error: <CircleX size={13} className="text-red" />,
    info: <Info size={13} className="text-fg-3" />,
  }[item.status];
  return (
    <div className="rise flex gap-2 text-[12.5px]">
      <span className="mt-[3px] flex w-3.5 shrink-0 justify-center">{icon}</span>
      <div className="min-w-0">
        {item.path ? (
          <button className={clsx('font-medium hover:underline', item.status === 'running' && 'text-fg-2')} onClick={() => openFile(item.path!)}>{item.title}</button>
        ) : <span className={clsx('font-medium', item.status === 'running' && 'text-fg-2')}>{item.title}</span>}
        {item.detail && <div className={clsx('whitespace-pre-line text-[11.5px]', item.status === 'error' ? 'text-red' : 'text-fg-3')}>{item.detail}</div>}
      </div>
    </div>
  );
}

function FixCard({ path }: { path: string }) {
  const a = useStore((s) => s.analyses[path]);
  const r = a?.result;
  if (!r) return null;
  const top = [...r.errors].sort((x, y) => 'hml'.indexOf(x.severity[0]) - 'hml'.indexOf(y.severity[0])).slice(0, 3);
  const added = r.hunks.reduce((n, h) => n + h.added.length, 0);
  const removed = r.hunks.reduce((n, h) => n + h.removed.length, 0);
  return (
    <div className="rise ml-5 overflow-hidden rounded-lg border border-line-2 bg-bg">
      <button onClick={() => openDiff(path)} className="flex w-full items-center gap-2 border-b border-line px-2.5 py-1.5 text-left hover:bg-bg-3">
        <GitCompareArrows size={13} className="text-accent" />
        <span className="truncate text-[12.5px] font-medium">{basename(path)}</span>
        <span className="text-[11.5px] text-green">+{added}</span>
        <span className="text-[11.5px] text-red">−{removed}</span>
        <div className="flex-1" />
        {a.status === 'applied' && <Badge tone="green"><Check size={10} />Applied</Badge>}
        {a.status === 'rejected' && <Badge>Rejected</Badge>}
      </button>
      <div className="space-y-1 px-2.5 py-2">
        {top.map((e, i) => (
          <button key={i} onClick={() => openFile(path, e.line)} className="flex w-full items-start gap-1.5 text-left text-[12px] hover:text-fg">
            <span className="mt-[2px]"><SeverityIcon severity={e.severity} size={12} /></span>
            <span className="min-w-0 text-fg-2"><span className="text-fg">{e.type}</span> · line {e.line}</span>
          </button>
        ))}
        {r.errors.length > 3 && <div className="pl-[18px] text-[11.5px] text-fg-3">+{r.errors.length - 3} more in Problems</div>}
      </div>
      {a.status === 'done' && !r.analyzeOnly && (
        <div className="flex gap-1.5 border-t border-line px-2.5 py-1.5">
          <Button size="sm" variant="ghost" onClick={() => openDiff(path)}>Review</Button>
          <div className="flex-1" />
          <Button size="sm" variant="ghost" onClick={() => rejectFix(path)} icon={<X size={12} />}>Reject</Button>
          <Button size="sm" variant="primary" onClick={() => acceptFix(path, true)} icon={<Check size={12} />}>Accept {plural(r.hunks.length, 'change')}</Button>
        </div>
      )}
    </div>
  );
}

function Composer() {
  const [text, setText] = useState('');
  const asking = useStore((s) => s.asking);
  const running = useStore((s) => !!s.running);
  const tab = useStore((s) => s.tabs.find((t) => t.id === s.activeTab));
  const file = tab?.path ? basename(tab.path) : null;

  const send = () => {
    const q = text.trim();
    if (!q || asking) return;
    setText('');
    void askAgent(q);
  };
  return (
    <div className="shrink-0 p-2.5 pt-0">
      <div className="rounded-lg border border-line-2 bg-bg transition-colors focus-within:border-accent/60">
        <textarea
          id="agent-input"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey) { e.preventDefault(); send(); }
          }}
          rows={2}
          placeholder={file ? `Ask about ${file}…` : 'Open a file, then ask about it…'}
          className="block max-h-40 w-full resize-none bg-transparent px-3 pt-2.5 text-[12.5px] outline-none placeholder:text-fg-3"
        />
        <div className="flex items-center gap-1 px-1.5 pb-1.5">
          {file && (
            <span className="flex max-w-[140px] items-center gap-1 rounded bg-bg-3 px-1.5 py-0.5 text-[11px] text-fg-2" title={tab?.path}>
              <FileCode size={11} /> <span className="truncate">{file}</span>
            </span>
          )}
          <ModelPicker compact />
          <div className="flex-1" />
          <Button size="sm" variant="ghost" disabled={running || (!activePath() && !useStore.getState().queue.length)} onClick={() => void debugActive()}
            icon={<Bug size={13} />} title={`Debug (${mod}+Enter)`}>
            Debug
          </Button>
          <button
            onClick={send}
            disabled={!text.trim() || asking}
            title="Send (Enter)"
            className="flex h-6 w-6 items-center justify-center rounded-md bg-accent text-on-accent transition-opacity disabled:opacity-35"
          >
            {asking ? <Spinner size={11} /> : <ArrowUp size={14} strokeWidth={2.4} />}
          </button>
        </div>
      </div>
    </div>
  );
}
