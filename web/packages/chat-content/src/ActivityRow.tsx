'use client';

import React, { useId, useRef, useState, type ReactNode } from 'react';
import { CodeOutlined, FileTextOutlined, RightOutlined, SearchOutlined, ToolOutlined } from '@ant-design/icons';
import { useTranslation, type Translate } from './host';
import type { PlannedStepStatus } from './plannedExecution';

export interface ActivityTool {
  id: string;
  name?: string;
  args?: string;
  result?: string;
  status?: string;
}

function formatValue(value?: string) {
  if (!value) return '';
  try { return JSON.stringify(JSON.parse(value), null, 2); } catch { return value; }
}

function ToolDetail({ tool, index, count }: { tool: ActivityTool; index: number; count: number }) {
  const { t } = useTranslation();
  return (
    <div className="bk-activity-payload min-w-0">
      <header className="flex items-center justify-between gap-2">
        <code className="break-all font-medium text-[var(--color-text-1)]">{tool.name}</code>
        {count > 1 && <span className="shrink-0 tabular-nums">{index + 1} / {count}</span>}
      </header>
      {tool.args && tool.args.trim() !== '{}' && <>
        <div>{t('chat.toolCall.params')}</div>
        <pre tabIndex={0} aria-label={t('chat.toolCall.params')}>{formatValue(tool.args)}</pre>
      </>}
      {tool.result && <>
        <div>{t('chat.toolCall.result')}</div>
        <pre tabIndex={0} aria-label={t('chat.toolCall.result')}>{formatValue(tool.result)}</pre>
      </>}
    </div>
  );
}

function action(tool: ActivityTool, running: boolean, t: Translate, count: number, outerLabel?: string) {
  const key = running ? 'running' : 'done';
  switch (tool.name) {
    case 'search_tools': {
      if (count > 1) return t('activity.search.' + key);
      let query: unknown;
      try { query = JSON.parse(tool.args || '{}')?.query; } catch { /* Arguments may still be streaming. */ }
      return typeof query === 'string' && /^[\p{L}\p{N} _-]{1,32}$/u.test(query) && query.trim()
        ? t('activity.query.' + key, undefined, { query: query.trim() })
        : t('activity.search.' + key);
    }
    case 'load_tools': return t('activity.load.' + key);
    case 'read_file': return t('activity.read.' + key);
    case 'grep':
    case 'list_files': return t('activity.find.' + key);
    case 'generate_attachment_file': return t('activity.generate.' + key);
    case 'execute':
    case 'execute_command':
    case 'shell': return t('activity.command.' + key);
    default: return t('activity.call.' + key, undefined, { name: outerLabel || tool.name || '' });
  }
}

function toolIcon(name?: string) {
  switch (name) {
    case 'search_tools':
    case 'grep':
    case 'list_files': return SearchOutlined;
    case 'read_file':
    case 'generate_attachment_file': return FileTextOutlined;
    case 'execute':
    case 'execute_command':
    case 'shell': return CodeOutlined;
    default: return ToolOutlined;
  }
}

export default function ActivityRow({ tools, objective, outerLabel, status, statusLabel, children, hasDetails, reveal }: {
  tools: ActivityTool[];
  objective?: string;
  outerLabel?: string;
  status: PlannedStepStatus;
  statusLabel: string;
  children?: ReactNode;
  hasDetails?: boolean;
  reveal?: boolean;
}): React.JSX.Element {
  const { t } = useTranslation();
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const [toggle, setToggle] = useState<boolean>();
  const open = toggle ?? Boolean(reveal);
  const first = tools[0];
  const Icon = toolIcon(first?.name);
  const running = status === 'running';
  const useAction = first?.name && (!objective || first.name === objective) && (running || status === 'done');
  const label = useAction
    ? action(first, running, t, tools.length, outerLabel)
    : (outerLabel && (!objective || objective === first?.name) ? outerLabel : objective || first?.name);
  const expandable = Boolean(hasDetails || tools.length);
  const body = <>
    <Icon aria-hidden className="shrink-0 text-sm" />
    <span className="min-w-0 break-words">{label}</span>
    {tools.length > 1 && <span className="shrink-0 tabular-nums">{t('activity.calls', undefined, { count: tools.length })}</span>}
    {status !== 'done' && !useAction && <span className="shrink-0">· {statusLabel}</span>}
    {expandable && <RightOutlined aria-hidden className="bk-activity-chevron shrink-0 text-[10px] transition-transform motion-reduce:transition-none" />}
  </>;
  return (
    <div className="min-w-0" data-activity-step={status}
      onKeyDown={event => {
        if (event.key !== 'Escape' || !open || event.defaultPrevented) return;
        event.preventDefault();
        event.stopPropagation();
        setToggle(false);
        button.current?.focus({ preventScroll: true });
      }}>
      {expandable ? (
        <button ref={button} className="bk-activity-action" type="button" id={id + '-action'} aria-controls={id} aria-expanded={open}
          onClick={() => setToggle(!open)}>{body}</button>
      ) : <div className="bk-activity-action">{body}</div>}
      {expandable && <div className="bk-activity-detail" id={id} role="region" aria-labelledby={id + '-action'} hidden={!open}>
        {open && <>
          {tools.map((tool, index) => <ToolDetail key={tool.id} tool={tool} index={index} count={tools.length} />)}
          {children}
        </>}
      </div>}
    </div>
  );
}
