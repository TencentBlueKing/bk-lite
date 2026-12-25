'use client';

import React, { useId, useRef, useState, type ReactNode } from 'react';
import { CodeOutlined, FileTextOutlined, RightOutlined, SearchOutlined, ToolOutlined } from '@ant-design/icons';
import { useTranslation, type Translate } from './host';
import { openApiOuterLabel } from './openApiCallLabel';
import type { PlannedStepStatus } from './plannedExecution';

export interface ActivityTool {
  id: string;
  name?: string;
  args?: string;
  result?: string;
  status?: string;
  httpStatus?: number;
}

// Older conversations marked every completed transport as a successful step.
export function recordedTool<T extends ActivityTool>(tool: T): T {
  if (!tool.result || (tool.name !== 'openapi_http' && tool.name !== 'generate_attachment_file')) return tool;
  try {
    const result = JSON.parse(tool.result);
    if (tool.name === 'generate_attachment_file') {
      return result?.skipped === true ? { ...tool, status: 'skipped' } : tool;
    }
    const code = result?.data?.status;
    const httpStatus = Number.isInteger(code) && code >= 100 && code <= 599 ? code : undefined;
    const failed = result?.success === false || httpStatus >= 400 || result?.data?.body?.result === false;
    return { ...tool, httpStatus, status: failed ? 'error' : tool.status };
  } catch {
    return tool;
  }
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
    case 'tool_search':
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

function CallRow({ tool, index, count, live }: {
  tool: ActivityTool;
  index: number;
  count: number;
  live: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const expandedId = useId();
  const button = useRef<HTMLButtonElement>(null);
  const failed = tool.status === 'error';
  const running = live && (tool.status === 'running' || tool.status === 'calling');
  const state = failed ? t('chat.plannedStep.failed', '失败')
    : tool.status === 'skipped' ? t('chat.plannedStep.skipped', '已跳过')
    : tool.status === 'completed' ? t('chat.plannedStep.done', '已完成')
    : running ? t('chat.plannedStep.running', '执行中') : t('chat.plannedStep.unconfirmed');
  const label = openApiOuterLabel(tool) || (tool.name === 'tool_search' || tool.name === 'search_tools' ? action(tool, running, t, 1) : tool.name);
  return (
    <div data-activity-step={failed ? 'failed' : undefined} onKeyDown={event => {
      if (event.key !== 'Escape' || !open) return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      button.current?.focus({ preventScroll: true });
    }}>
      <button type="button" ref={button} className="bk-activity-action" aria-controls={expandedId}
        aria-expanded={open} onClick={() => setOpen(value => !value)}>
        <span className="shrink-0 tabular-nums">{index + 1}</span>
        <span className="min-w-0 flex-1 truncate" title={label}>{label}</span>
        <span className="shrink-0 text-xs tabular-nums">{tool.httpStatus} {state}</span>
        <RightOutlined aria-hidden className="bk-activity-chevron shrink-0 text-[10px]" />
      </button>
      <div hidden={!open} id={expandedId}>
        {open && <ToolDetail tool={tool} index={index} count={count} />}
      </div>
    </div>
  );
}

function toolIcon(name?: string) {
  switch (name) {
    case 'tool_search':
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
  const failedCalls = tools.filter(tool => tool.status === 'error').length;
  const endpoint = tools.length === 1 && (!objective || objective === first?.name) ? outerLabel || openApiOuterLabel(first) || undefined : undefined;
  const expandable = Boolean(hasDetails || tools.length);
  const [showAll, setShowAll] = useState(false);
  const preview = 10;
  const body = <>
    <Icon aria-hidden className="shrink-0 text-sm" />
    <span className={endpoint ? 'min-w-0 truncate' : 'min-w-0 break-words'} title={endpoint}>{endpoint || label}</span>
    {endpoint && first.httpStatus && <span className="tabular-nums">{first.httpStatus}</span>}
    {tools.length > 1 && <span className="shrink-0 tabular-nums">{t('activity.calls', undefined, { count: tools.length })}</span>}
    {tools.length > 1 && failedCalls > 0 && <span className="shrink-0 text-[var(--color-fail)]">{t('activity.failedCalls', undefined, { count: failedCalls })}</span>}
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
          {tools.length === 1 ? <ToolDetail tool={first} index={0} count={1} /> : <>
            {tools.slice(0, showAll ? tools.length : preview).map((tool, index) => (
              <CallRow key={tool.id} tool={tool} index={index} count={tools.length} live={running} />
            ))}
            {tools.length > preview && <button type="button" className="bk-activity-action"
              onClick={() => setShowAll(value => !value)}>
              {showAll ? t('activity.less') : t('activity.remaining', undefined, { count: tools.length - preview })}
            </button>}
          </>}
          {children}
        </>}
      </div>}
    </div>
  );
}
