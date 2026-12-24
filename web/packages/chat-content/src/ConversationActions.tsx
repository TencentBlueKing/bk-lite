'use client';

import React, { useEffect, useRef, useState } from 'react';
import {
  BranchesOutlined, CheckOutlined, CopyOutlined, DislikeFilled, DislikeOutlined, EditOutlined,
  FormOutlined, LikeFilled, LikeOutlined, ReloadOutlined,
} from '@ant-design/icons';
import { useTranslation } from './host';
import { isImeCompositionKeyboardEvent, useImeEnterGuard } from './imeKeyboard';

type Rating = 'like' | 'dislike' | null;

export interface ConversationActionsProps {
  role: 'user' | 'assistant';
  text: string;
  latest?: boolean;
  feedback?: Rating;
  onFeedback?: (value: Rating) => Promise<void>;
  onFeedbackDetail?: () => void;
  onEdit?: () => void;
  onFork?: () => void;
  onRetry?: () => void;
  disabled?: boolean;
}

const buttonClass = 'inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-md border-0 bg-transparent p-0 text-base text-[var(--color-text-3)] transition-colors hover:bg-[var(--color-fill-2)] hover:text-[var(--color-text-1)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--color-primary)] aria-pressed:text-[var(--color-text-1)] disabled:cursor-default disabled:opacity-50 motion-reduce:transition-none [@media(pointer:coarse)]:h-9 [@media(pointer:coarse)]:w-9';

async function copyMarkdown(text: string) {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);

  // Insecure intranet origins may not expose the Clipboard API.
  const focus = document.activeElement;
  const field = document.createElement('textarea');
  field.className = 'fixed -left-full top-0 opacity-0';
  field.value = text;
  document.body.appendChild(field);
  try {
    field.select();
    if (!document.execCommand('copy')) throw new Error('copy');
  } finally {
    field.remove();
    if (focus instanceof HTMLElement) focus.focus({ preventScroll: true });
  }
}

export function ConversationActions({
  role, text, latest, feedback, onFeedback, onFeedbackDetail, onEdit, onFork, onRetry, disabled,
}: ConversationActionsProps) {
  const { t } = useTranslation();
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<'copied' | 'copyFailed' | 'feedbackFailed'>();
  const reset = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const assistant = role === 'assistant';
  const busy = saving || disabled;
  const copied = notice === 'copied';
  const show = (value?: typeof notice) => {
    clearTimeout(reset.current);
    setNotice(value);
    if (value) reset.current = setTimeout(() => setNotice(undefined), 1600);
  };
  useEffect(() => () => clearTimeout(reset.current), []);

  const vote = async (rating: Exclude<Rating, null>) => {
    if (!onFeedback || busy) return;
    setSaving(true);
    show();
    try {
      await onFeedback(feedback === rating ? null : rating);
    } catch {
      show('feedbackFailed');
    } finally {
      setSaving(false);
    }
  };
  const copy = async () => {
    try {
      await copyMarkdown(text);
      show('copied');
    } catch {
      show('copyFailed');
    }
  };

  const action = (name: string, icon: React.ReactNode, invoke: () => void, pressed?: boolean) => {
    const label = t('conversationActions.' + name);
    return (
      <button type="button" className={buttonClass} aria-label={label} aria-pressed={pressed}
        title={pressed ? t('conversationActions.undo') : label} disabled={invoke !== copy && busy} onClick={() => invoke()}>
        {icon}
      </button>
    );
  };
  const canCopy = Boolean(text.trim());
  if (!canCopy && !onFork && !(assistant ? onFeedback || onRetry : onEdit)) return null;
  return (
    <div className={`bk-message-actions mt-1 flex w-full min-w-0 items-center gap-0.5 transition-opacity duration-150 motion-reduce:transition-none ${assistant ? '-ml-1.5' : 'justify-end'}`}
      data-visible={Boolean((assistant && latest) || notice || saving)}>
      {canCopy && action(copied ? 'copied' : 'copy', copied ? <CheckOutlined /> : <CopyOutlined />, copy)}
      {!assistant && onEdit && action('edit', <EditOutlined />, onEdit)}
      {assistant && onFeedback && <>
        {action('like', feedback === 'like' ? <LikeFilled /> : <LikeOutlined />, () => void vote('like'), feedback === 'like')}
        {action('dislike', feedback === 'dislike' ? <DislikeFilled /> : <DislikeOutlined />, () => void vote('dislike'), feedback === 'dislike')}
      </>}
      {onFork && action('fork', <BranchesOutlined />, onFork)}
      {assistant && feedback && onFeedbackDetail && action('details', <FormOutlined />, onFeedbackDetail)}
      {assistant && onRetry && action('retry', <ReloadOutlined />, onRetry)}
      {notice && !copied && <span role="alert" className="truncate text-xs text-[var(--color-fail)]">{t('conversationActions.' + notice)}</span>}
    </div>
  );
}

export interface ConversationEditProps {
  text: string;
  onSubmit: (text: string) => Promise<boolean>;
  onCancel: () => void;
  userTextLimit?: number;
}

export function ConversationEdit({ text, onSubmit, onCancel, userTextLimit }: ConversationEditProps) {
  const { t } = useTranslation();
  const ime = useImeEnterGuard();
  const [draft, setDraft] = useState(text);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const tooLong = userTextLimit != null && Array.from(draft).length > userTextLimit;
  const canSave = !saving && !tooLong && Boolean(draft.trim()) && draft !== text;
  const submit = async () => {
    if (!canSave) return;
    setFailed(false);
    setSaving(true);
    try {
      if (!await onSubmit(draft)) setFailed(true);
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="bk-composer w-full min-w-0 rounded-2xl border border-solid bg-[var(--color-bg)] p-3"
      onKeyDown={event => {
        if (event.key !== 'Escape') return;
        event.stopPropagation();
        if (!saving && !isImeCompositionKeyboardEvent(event)) onCancel();
      }}>
      <textarea autoFocus rows={3} value={draft} readOnly={saving} aria-invalid={tooLong}
        aria-label={t('conversationActions.edit')}
        className="block max-h-60 min-h-16 w-full resize-y border-0 bg-transparent p-0 text-sm leading-relaxed text-[var(--color-text-1)] outline-none [field-sizing:content]"
        onChange={event => { setDraft(event.target.value); setFailed(false); }}
        onCompositionStart={ime.onCompositionStart}
        onCompositionEnd={ime.onCompositionEnd}
        onKeyDown={event => {
          if (ime.handleEnterKey(event) && !event.repeat) void submit();
        }} />
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
        {tooLong || failed ? (
          <span role="alert" className="text-[var(--color-fail)]">
            {tooLong ? t('conversation.limit', undefined, { limit: userTextLimit }) : t('conversationActions.sendFailed')}
          </span>
        ) : <span className="text-[var(--color-text-2)]">{t('conversationActions.branchHint')}</span>}
        <div className="ml-auto flex gap-1.5">
          <button type="button" disabled={saving} onClick={onCancel}
            className="cursor-pointer rounded-lg border-0 bg-transparent px-3 py-2 text-[var(--color-text-1)] hover:bg-[var(--color-fill-2)] disabled:opacity-50">
            {t('conversationActions.cancel')}
          </button>
          <button type="button" disabled={!canSave} onClick={submit}
            className="cursor-pointer rounded-lg border-0 bg-[var(--color-text-1)] px-3 py-2 font-medium text-[var(--color-bg)] disabled:cursor-default disabled:opacity-40">
            {t('conversationActions.save')}
          </button>
        </div>
      </div>
    </div>
  );
}
