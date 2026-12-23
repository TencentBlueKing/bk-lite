'use client';

import React, { useEffect, useId, useRef, useState } from 'react';
import {
  ArrowUpOutlined, ArrowRightOutlined, CheckOutlined, DownOutlined, UpOutlined, CloseOutlined, EditOutlined,
  PauseCircleOutlined, PlayCircleOutlined, SendOutlined,
} from '@ant-design/icons';
import { useTranslation } from './host';
import type { TurnReceipt } from './conversationRun';
import { isImeCompositionKeyboardEvent, useImeEnterGuard } from './imeKeyboard';

export interface PendingMessage {
  id: string;
  text: string;
  state: 'queued' | 'unread' | 'pending' | 'read' | 'unknown';
  editable?: boolean;
  version?: number;
  up?: string;
  down?: string;
  canSteer?: boolean;
  files?: string[];
}

export interface ConversationComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (text: string) => void;
  onSteer?: (text: string) => void;
  onStop?: () => void;
  onPaste?: React.ClipboardEventHandler<HTMLTextAreaElement>;
  loading?: boolean;
  waiting?: boolean;
  disabled?: boolean;
  placeholder?: string;
  userTextLimit?: number;
  hasAttachments?: boolean;
  actions?: React.ReactNode;
  history?: string[];
  historySession?: string;
  pending?: PendingMessage[];
  onMove?: (id: string, direction: 'up' | 'down', neighbor: string) => void;
  onPromote?: (id: string) => void;
  paused?: boolean;
  onResume?: () => void;
  onEdit?: (id: string, text: string) => void | Promise<boolean>;
  onRemove?: (id: string) => void;
  onResend?: (id: string, text: string) => void | Promise<boolean>;
}

const actionClass = 'inline-flex h-7 w-6 shrink-0 cursor-pointer items-center justify-center rounded-md border-0 bg-transparent p-0 text-sm text-[var(--color-text-2)] hover:bg-[var(--color-fill-2)] hover:text-[var(--color-text-1)] disabled:cursor-default disabled:opacity-40 [@media(pointer:coarse)]:w-8 [@media(pointer:coarse)]:h-8';

type RowProps = Pick<ConversationComposerProps, 'onEdit' | 'onRemove' | 'onResend' | 'onMove' | 'onPromote' | 'userTextLimit'>;

function PendingRow({ item, onEdit, onRemove, onResend, onMove, onPromote, userTextLimit }: RowProps & { item: PendingMessage }) {
  const { t } = useTranslation();
  const ime = useImeEnterGuard();
  const previewId = useId();
  const preview = useRef<HTMLButtonElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [edit, setEdit] = useState<{ draft: string; version?: number }>();
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const queued = item.state === 'queued';
  const canChange = queued || item.state === 'unread';
  const save = queued ? onEdit : onResend;
  const saveLabel = t(queued ? 'conversation.save' : 'conversation.resend');
  const reason = item.canSteer === false ? t('conversation.cannotSteer') : undefined;
  const restoreEditFocus = useRef(false);

  useEffect(() => {
    if (!edit && restoreEditFocus.current) {
      editButton.current?.focus({ preventScroll: true });
      restoreEditFocus.current = false;
    }
  }, [edit]);

  if (edit && canChange && save) {
    const changed = edit.version !== item.version;
    const tooLong = userTextLimit != null && Array.from(edit.draft).length > userTextLimit;
    const valid = !saving && !changed && !tooLong && Boolean(edit.draft.trim());
    const close = () => {
      restoreEditFocus.current = true;
      setEdit(undefined);
      setFailed(false);
    };
    const submit = async () => {
      if (!valid) return;
      setSaving(true);
      setFailed(false);
      try {
        const result = save(item.id, edit.draft.trim());
        if (result === undefined || await result) close();
        else setFailed(true);
      } catch {
        setFailed(true);
      } finally {
        setSaving(false);
      }
    };
    return (
      <div className="flex flex-wrap items-start gap-1 py-1" onKeyDown={event => {
        if (event.key !== 'Escape') return;
        event.stopPropagation();
        if (!saving && !isImeCompositionKeyboardEvent(event)) close();
      }}>
        <textarea
          autoFocus
          aria-label={t('conversation.edit')}
          aria-invalid={tooLong}
          readOnly={saving}
          className="min-w-0 flex-1 resize-y rounded-md border border-[var(--color-border-2)] bg-[var(--color-bg)] px-2 py-1 text-sm text-[var(--color-text-1)]"
          value={edit.draft}
          rows={2}
          onChange={e => { setEdit({ ...edit, draft: e.target.value }); setFailed(false); }}
          onCompositionStart={ime.onCompositionStart}
          onCompositionEnd={ime.onCompositionEnd}
          onKeyDown={e => {
            if (ime.handleEnterKey(e) && !e.repeat) void submit();
          }}
        />
        <button className={actionClass} type="button" aria-label={saveLabel} title={saveLabel} disabled={!valid}
          onClick={submit}>{queued ? <CheckOutlined /> : <SendOutlined />}</button>
        <button className={actionClass} type="button" aria-label={t('conversation.cancelEdit')} title={t('conversation.cancelEdit')}
          disabled={saving} onClick={close}><CloseOutlined /></button>
        {(changed || tooLong || failed) && <span role="alert" className="w-full text-xs text-[var(--color-fail)]">
          {changed ? t('conversation.changed') : tooLong ? t('conversation.limit', undefined, { limit: userTextLimit }) : t('conversation.saveFailed')}
        </span>}
      </div>
    );
  }

  const move = (direction: 'up' | 'down', icon: React.ReactNode) => {
    const neighbor = item[direction];
    if (!neighbor || !onMove) return null;
    const label = t(direction === 'up' ? 'conversation.moveUp' : 'conversation.moveDown');
    return <button type="button" className={actionClass} aria-label={label} title={label}
      onClick={() => onMove(item.id, direction, neighbor)}>{icon}</button>;
  };
  return (
    <div className="min-w-0 py-0.5 text-[13px]" onKeyDown={event => {
      if (event.key !== 'Escape' || !expanded) return;
      event.stopPropagation();
      setExpanded(false);
      preview.current?.focus({ preventScroll: true });
    }}>
      <div className="flex min-w-0 items-center">
        <span role="status" className="mr-1.5 shrink-0 text-xs text-[var(--color-text-2)]">{t('conversation.' + item.state)}</span>
        <button ref={preview} type="button" aria-expanded={expanded} aria-controls={previewId} title={t('conversation.preview')}
          className="mr-1 min-w-0 flex-1 cursor-pointer truncate rounded border-0 bg-transparent p-0 text-left text-[13px] text-[var(--color-text-1)] hover:bg-[var(--color-fill-2)]"
          onClick={() => setExpanded(!expanded)}>{expanded ? t('conversation.hidePreview') : item.text}</button>
        {move('up', <UpOutlined />)}
        {move('down', <DownOutlined />)}
        {queued && onPromote && item.canSteer != null && (
          <span className="inline-flex" title={reason || t('conversation.steer')}>
            <button type="button" className={actionClass} aria-label={t('conversation.steer')} disabled={!item.canSteer}
              aria-describedby={reason ? previewId + '-reason' : undefined} onClick={() => onPromote(item.id)}><ArrowRightOutlined /></button>
          </span>
        )}
        {canChange && save && item.editable !== false && (
          <button type="button" ref={editButton} className={actionClass} aria-label={t('conversation.edit')} title={t('conversation.edit')}
            onClick={() => setEdit({ draft: item.text, version: item.version })}><EditOutlined /></button>
        )}
        {item.state === 'unread' && onResend && (
          <button type="button" className={actionClass} aria-label={t('conversation.resend')} title={t('conversation.resend')}
            onClick={() => onResend(item.id, item.text)}><SendOutlined /></button>
        )}
        {canChange && onRemove && (
          <button type="button" className={actionClass} aria-label={t('conversation.remove')} title={t('conversation.remove')}
            onClick={() => onRemove(item.id)}><CloseOutlined /></button>
        )}
      </div>
      <div id={previewId} hidden={!expanded} className="whitespace-pre-wrap break-words py-1 leading-5 [overflow-wrap:anywhere]">
        {expanded && <>
          {item.text}
          {item.editable && !!item.files?.length && <div className="text-xs">{item.files.join('、')}</div>}
        </>}
        {reason && <div id={previewId + '-reason'} className="mt-1 text-xs text-[var(--color-text-2)]">{reason}</div>}
      </div>
    </div>
  );
}

export function ConversationComposer({
  value, onChange, onSubmit, onStop, onSteer, onPaste, placeholder, loading = false, waiting,
  disabled, userTextLimit, hasAttachments, actions, pending, paused, onResume, onEdit, onRemove, onResend,
  history, historySession, onMove, onPromote,
}: ConversationComposerProps) {
  const { t } = useTranslation();
  const ime = useImeEnterGuard();
  const input = useRef<HTMLTextAreaElement>(null);
  const recall = useRef<{ session?: string; entries: string[]; index: number } | null>(null);
  const text = value.trim();
  const overLimit = userTextLimit != null && Array.from(value).length > userTextLimit;
  const steer = loading && !waiting && !hasAttachments ? onSteer : undefined;
  const canSubmit = !disabled && !overLimit && Boolean(text || hasAttachments);
  const sendTitle = t('conversation.send');

  useEffect(() => {
    const node = input.current;
    if (!node) return;
    const resize = () => {
      node.style.height = 'auto';
      node.style.height = node.scrollHeight + 'px';
    };
    resize();
    if (typeof ResizeObserver === 'undefined') return;
    let width = node.clientWidth;
    const observer = new ResizeObserver(() => {
      if (node.clientWidth === width) return;
      width = node.clientWidth;
      resize();
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [value]);

  const submit = (queue = false) => {
    if (!canSubmit) return;
    recall.current = null;
    if (steer && !queue) steer(text);
    else onSubmit(text);
  };

  const navigateHistory = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (!['ArrowUp', 'ArrowDown', 'Escape'].includes(event.key)) return;
    if (isImeCompositionKeyboardEvent(event)) {
      if (event.key === 'Escape') event.stopPropagation();
      return;
    }
    if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
    let cursor = recall.current;
    if (cursor && (cursor.session !== historySession || cursor.entries[cursor.index] !== value)) cursor = recall.current = null;
    if (event.key === 'Escape') {
      if (!cursor) return;
      event.stopPropagation();
    } else {
      const { selectionStart, selectionEnd } = event.currentTarget;
      if (selectionStart !== selectionEnd) return;
      const up = event.key === 'ArrowUp';
      if ((up ? value.slice(0, selectionStart) : value.slice(selectionEnd)).includes('\n')) return;
      if (!cursor) {
        if (!up || !history?.length || hasAttachments || waiting) return;
        cursor = { session: historySession, entries: [...history, value], index: history.length };
      }
    }
    event.preventDefault();
    const last = cursor.entries.length - 1;
    cursor.index = event.key === 'Escape' ? last : Math.max(0, cursor.index + (event.key === 'ArrowUp' ? -1 : 1));
    recall.current = cursor.index === last ? null : cursor;
    onChange(cursor.entries[cursor.index]);
  };

  return (
    <div className="min-w-0 text-[var(--color-text-1)]">
      {(paused || !!pending?.length) && (
        <div className="mx-1 max-h-40 overflow-y-auto rounded-t-2xl bg-[var(--color-fill-1)] px-3 py-1">
          {paused && (
            <div className="flex flex-wrap items-center justify-between gap-1 py-1 text-xs">
              <span className="inline-flex items-center gap-1"><PauseCircleOutlined aria-hidden />{t('conversation.paused')}</span>
              {onResume && (
                <button type="button" className="inline-flex cursor-pointer items-center gap-1 rounded-md border-0 bg-transparent p-1 text-[var(--color-text-1)] hover:bg-[var(--color-fill-2)]"
                  onClick={onResume}><PlayCircleOutlined aria-hidden />{t('conversation.resume')}</button>
              )}
            </div>
          )}
          {pending?.map(item => (
            <PendingRow key={item.id} item={item} onEdit={onEdit} onResend={onResend} onRemove={onRemove}
              onMove={onMove} onPromote={onPromote} userTextLimit={userTextLimit} />
          ))}
        </div>
      )}
      <div className="bk-composer min-w-0 rounded-[20px] border border-solid border-[var(--color-border-2)] bg-[var(--color-bg)] px-2.5 pb-2 pt-2.5 transition-colors">
        <textarea
          ref={input}
          rows={1}
          aria-label={placeholder || t('conversation.input')}
          aria-invalid={overLimit}
          placeholder={placeholder || t('conversation.input')}
          value={value}
          className="block max-h-40 min-h-6 w-full resize-none overflow-y-auto border-0 bg-transparent px-1.5 py-0 text-sm leading-6 text-[var(--color-text-1)] outline-none placeholder:text-[var(--color-text-3)]"
          onChange={e => { recall.current = null; onChange(e.target.value); }}
          onPaste={onPaste}
          onCompositionStart={ime.onCompositionStart}
          onCompositionEnd={ime.onCompositionEnd}
          onKeyDown={e => {
            if (ime.handleEnterKey(e) && !e.repeat) submit(e.metaKey || e.ctrlKey);
            else navigateHistory(e);
          }}
        />
        {overLimit && <div role="alert" className="mb-1 px-1 text-xs text-[var(--color-fail)]">{t('conversation.limit', undefined, { limit: userTextLimit })}</div>}
        <div className="mt-2 flex min-w-0 flex-wrap items-center justify-between gap-1">
          <div className="flex min-w-0 flex-wrap items-center gap-1 text-[var(--color-text-2)]">{actions}</div>
          <div className="ml-auto flex items-center gap-1.5">
            {(loading || waiting) && onStop && (
              <button type="button" className="bk-composer-round" title={t('conversation.stop')} aria-label={t('conversation.stop')} onClick={onStop}>
                <span aria-hidden className="block h-2.5 w-2.5 rounded-sm bg-current" />
              </button>
            )}
            {(!loading || text || hasAttachments || !onStop) && (
              <button type="button" className="bk-composer-round" title={sendTitle} aria-label={sendTitle} disabled={!canSubmit}
                onClick={() => { submit(); input.current?.focus({ preventScroll: true }); }}>
                <ArrowUpOutlined aria-hidden />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export function ConversationReceipt({ receipt }: { receipt?: TurnReceipt }) {
  const { t } = useTranslation();
  if (!receipt || (!receipt.read.length && receipt.status !== 'stopped')) return null;
  return (
    <div className="mt-1 max-w-full self-end break-words text-right text-xs text-[var(--color-text-2)]">
      {receipt.read.map(item => (
        <div key={item.id}>{t('conversation.read')} · {item.message}</div>
      ))}
      {receipt.status === 'stopped' && <span role="status">{t('conversation.stopped')}</span>}
    </div>
  );
}
