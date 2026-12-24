'use client';

import React, { useEffect, useState } from 'react';
import { ClockCircleOutlined, InfoCircleOutlined } from '@ant-design/icons';
import { useTranslation } from './host';
import type { ChatTurnStatusState } from './chatTurnStatusState';

const secondsBeforeElapsed = 10;

function ElapsedWait({ startedAt }: { startedAt?: number }) {
  const { t } = useTranslation();
  const [mountedAt] = useState(Date.now);
  const [now, setNow] = useState(Date.now);
  const since = typeof startedAt === 'number' && Number.isFinite(startedAt) ? startedAt : mountedAt;

  useEffect(() => {
    const timer = globalThis.setInterval(() => setNow(Date.now()), 1000);
    return () => globalThis.clearInterval(timer);
  }, []);

  const seconds = Math.max(0, Math.floor((now - since) / 1000));
  if (seconds < secondsBeforeElapsed) return null;
  return (
    <span role="timer" aria-live="off" className="shrink-0 tabular-nums text-[var(--color-text-2)]">
      {t('chat.turnStatus.elapsed', '已等待 {seconds} 秒', { seconds })}
    </span>
  );
}

export default function ChatTurnStatus({
  state,
  inline = false,
  onViewProcess,
  onViewConfirmation,
  className = '',
}: {
  state: ChatTurnStatusState | null;
  inline?: boolean;
  onViewProcess?: () => void;
  onViewConfirmation?: () => void;
  className?: string;
}): React.JSX.Element | null {
  const { t } = useTranslation();
  if (!state) return null;

  const { phase } = state;
  const waiting = phase === 'awaiting_confirmation' || phase === 'awaiting_target';
  const unconfirmed = phase === 'unconfirmed';
  const running = !waiting && !unconfirmed;
  const taskId = 'taskId' in state ? state.taskId : undefined;
  const phaseKey = unconfirmed && taskId ? 'unconfirmed_job' : phase;
  const text = t(`chat.turnStatus.${phaseKey}`, undefined, taskId ? { id: taskId } : undefined);
  if (inline && running) {
    return (
      <div data-chat-turn-status={phase} className="flex min-w-0 items-center gap-2 text-[13px] leading-6 text-[var(--color-text-2)]">
        <span aria-hidden className="h-2 w-2 shrink-0 rounded-full bg-current motion-safe:animate-pulse" />
        <span role="status">{text}</span>
      </div>
    );
  }
  const showsConfirmation = waiting && onViewConfirmation;
  const onView = showsConfirmation ? onViewConfirmation : onViewProcess;

  return (
    <div
      data-chat-turn-status={phase}
      className={`flex min-h-8 min-w-0 items-center gap-x-2 px-1 text-xs leading-5 text-[var(--color-text-1)] ${className}`}
    >
      {running ? (
        <span
          aria-hidden="true"
          className="h-3.5 w-3.5 shrink-0 rounded-full border-2 border-solid border-[var(--color-primary)] border-r-transparent motion-safe:animate-spin"
        />
      ) : (
        <span aria-hidden="true" className="shrink-0 text-sm text-[var(--color-text-2)]">
          {waiting ? <ClockCircleOutlined /> : <InfoCircleOutlined />}
        </span>
      )}
      <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2">
        <span role="status" aria-live="polite" aria-atomic="true" className="min-w-0 break-words font-medium">
          {text}
        </span>
        {running && <ElapsedWait key={`${phase}-${taskId ?? ''}`} startedAt={'startedAt' in state ? state.startedAt : undefined} />}
      </div>
      {onView && (
        <button
          type="button"
          onClick={onView}
          className="min-h-8 shrink-0 cursor-pointer rounded-md border-0 bg-transparent px-1.5 font-medium text-[var(--color-text-2)] hover:bg-[var(--color-fill-2)] hover:text-[var(--color-text-1)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--color-primary)]"
        >
          {showsConfirmation ? t('chat.turnStatus.viewConfirmation', '查看确认') : t('chat.turnStatus.viewProcess', '查看过程')}
        </button>
      )}
    </div>
  );
}
