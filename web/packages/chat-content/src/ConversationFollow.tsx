'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowDownOutlined } from '@ant-design/icons';
import { useTranslation } from './host';

interface FollowProps {
  scroller: React.RefObject<HTMLDivElement | null>;
  revision: unknown;
}

export function ConversationFollow({ scroller, revision }: FollowProps) {
  const { t } = useTranslation();
  const following = useRef(true);
  const [detached, setDetached] = useState(false);
  const follow = useCallback(() => {
    const el = scroller.current;
    if (el && following.current && el.clientHeight) el.scrollTop = el.scrollHeight;
  }, [scroller]);

  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const handleScroll = () => {
      if (!el.clientHeight) return;
      following.current = el.scrollHeight - el.clientHeight - el.scrollTop <= 32;
      setDetached(!following.current);
    };
    // Opening a long receipt should keep its trigger in view instead of following the new bottom.
    let frame = 0;
    const onDisclosure = (event: MouseEvent) => {
      const button = event.target instanceof Element &&
        event.target.closest('.bk-activity-action[aria-controls], [data-execution-plan-toggle]');
      if (!button) return;
      following.current = false;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (button.getAttribute('aria-expanded') === 'true') {
          const bounds = el.getBoundingClientRect();
          const row = button.getBoundingClientRect();
          const details = button.nextElementSibling;
          if (details) {
            const overflow = details.getBoundingClientRect().bottom - bounds.bottom;
            const available = row.top - bounds.top;
            el.scrollTop += Math.max(0, Math.min(overflow, available));
          }
        }
        handleScroll();
      });
    };
    el.addEventListener('click', onDisclosure, true);
    el.addEventListener('scroll', handleScroll, { passive: true });
    const resize = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => {
      if (following.current) follow();
      else handleScroll();
    }) : undefined;
    resize?.observe(el);
    const thread = el.querySelector('.bk-conversation-thread');
    if (thread) resize?.observe(thread);
    return () => {
      cancelAnimationFrame(frame);
      el.removeEventListener('click', onDisclosure, true);
      el.removeEventListener('scroll', handleScroll);
      resize?.disconnect();
    };
  }, [follow, scroller]);

  useEffect(follow, [follow, revision]);

  if (!detached) return null;
  return (
    <button
      className="absolute bottom-full left-1/2 z-10 mb-2 inline-flex h-8 w-8 -translate-x-1/2 cursor-pointer items-center justify-center rounded-full border border-solid border-[var(--color-border-2)] bg-[var(--color-bg)] text-sm text-[var(--color-text-1)] hover:bg-[var(--color-fill-1)]"
      aria-label={t('conversation.bottom')}
      title={t('conversation.bottom')}
      type="button"
      onClick={() => { following.current = true; setDetached(false); follow(); }}
    >
      <ArrowDownOutlined />
    </button>
  );
}

export function ConversationEmpty({ guide, onSelect, compact = false }: {
  guide?: string;
  onSelect?: (question: string) => void;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  const questions: string[] = [];
  const intro = (guide || '').replace(/\[([^\]]+)\]/g, (_, question: string) => {
    if (question.trim()) questions.push(question.trim());
    return '';
  }).trim();
  if (!intro && !questions.length && compact) return null;
  return (
    <div className={compact ? 'mb-4 space-y-2.5' : 'mx-auto flex min-h-full w-full max-w-lg flex-1 flex-col items-center justify-center gap-4 px-3 py-6 text-center'}>
      {(intro || !questions.length) && (
        <div className={`max-w-full whitespace-pre-wrap break-words text-[var(--color-text-1)] ${compact ? 'text-[13px] leading-relaxed' : 'text-lg font-medium leading-snug'}`}>
          {intro || t('conversation.empty')}
        </div>
      )}
      {!!questions.length && (
        <div className={`flex max-w-full flex-wrap gap-2 ${compact ? '' : 'justify-center'}`}>
          {questions.map((question, index) => (
            <button type="button" key={index} onClick={() => onSelect?.(question)}
              className="max-w-full cursor-pointer break-words rounded-xl border border-solid border-[var(--color-border-2)] bg-transparent px-3 py-2 text-left text-[13px] text-[var(--color-text-2)] transition-colors hover:bg-[var(--color-fill-1)] hover:text-[var(--color-text-1)]">
              {question}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
