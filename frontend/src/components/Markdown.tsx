import { Fragment, useState, type ReactNode } from 'react';
import { Check, Copy } from 'lucide-react';

/** Small, safe Markdown renderer for model answers: code blocks, inline code, bold, lists, headings. No HTML. */
export function Markdown({ text }: { text: string }) {
  const parts = text.split(/```([\w+-]*)\n?([\s\S]*?)```/g);
  const out: ReactNode[] = [];
  for (let i = 0; i < parts.length; i += 3) {
    out.push(<Blocks key={`t${i}`} text={parts[i]} />);
    if (i + 2 < parts.length) out.push(<CodeBlock key={`c${i}`} lang={parts[i + 1]} code={parts[i + 2].replace(/\n$/, '')} />);
  }
  return <div className="md selectable">{out}</div>;
}

function Blocks({ text }: { text: string }) {
  const lines = text.split('\n');
  const nodes: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  let para: string[] = [];
  const flushPara = () => { if (para.length) { nodes.push(<p key={nodes.length}>{inline(para.join(' '))}</p>); para = []; } };
  const flushList = () => {
    if (!list) return;
    const items = list.items.map((it, k) => <li key={k}>{inline(it)}</li>);
    nodes.push(list.ordered ? <ol key={nodes.length}>{items}</ol> : <ul key={nodes.length}>{items}</ul>);
    list = null;
  };
  for (const raw of lines) {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*]\s+(.*)/);
    const num = line.match(/^\s*\d+[.)]\s+(.*)/);
    const head = line.match(/^#{1,4}\s+(.*)/);
    if (bullet || num) {
      flushPara();
      const ordered = !!num;
      if (!list || list.ordered !== ordered) { flushList(); list = { ordered, items: [] }; }
      list.items.push((bullet ?? num)![1]);
    } else if (head) {
      flushPara(); flushList();
      nodes.push(<h3 key={nodes.length}>{inline(head[1])}</h3>);
    } else if (!line.trim()) {
      flushPara(); flushList();
    } else {
      flushList();
      para.push(line);
    }
  }
  flushPara(); flushList();
  return <>{nodes}</>;
}

function inline(text: string): ReactNode {
  const tokens = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return tokens.map((t, i) => {
    if (t.startsWith('`') && t.endsWith('`') && t.length > 1) return <code key={i}>{t.slice(1, -1)}</code>;
    if (t.startsWith('**') && t.endsWith('**') && t.length > 4) return <strong key={i}>{t.slice(2, -2)}</strong>;
    return <Fragment key={i}>{t}</Fragment>;
  });
}

function CodeBlock({ lang, code }: { lang: string; code: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="group relative my-2 overflow-hidden rounded-md border border-line bg-bg">
      <div className="flex h-6 items-center justify-between border-b border-line px-2 text-[10.5px] text-fg-3">
        <span>{lang || 'code'}</span>
        <button
          className="flex items-center gap-1 opacity-0 transition-opacity hover:text-fg group-hover:opacity-100"
          onClick={() => { void navigator.clipboard?.writeText(code); setCopied(true); setTimeout(() => setCopied(false), 1200); }}
        >
          {copied ? <Check size={11} /> : <Copy size={11} />} {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="overflow-x-auto px-3 py-2 font-mono text-[12px] leading-[18px]">{code}</pre>
    </div>
  );
}
