'use client';

import React, { useEffect, useState } from 'react';
import { useTranslation } from './host';
import type { PlannedExecutionActivity } from './plannedExecution';

export default function JobFollowupProgress({ progress }: { progress: PlannedExecutionActivity }): React.JSX.Element {
  const { t } = useTranslation();
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [progress.startedAt]);
  const seconds = Math.max(0, Math.floor((now - progress.startedAt) / 1000));
  return (
    <div className="my-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--color-text-2)]">
      <span role="status" className="inline-flex items-center gap-1.5">
        <span aria-hidden="true" className="h-3.5 w-3.5 shrink-0 rounded-full border-2 border-solid border-[var(--color-primary)] border-r-transparent motion-safe:animate-spin" />
        {t(`chat.followup.${progress.activity}`, undefined, { id: progress.taskId })}
      </span>
      <span role="timer" aria-live="off" className="tabular-nums text-[var(--color-text-3)]">
        {t('chat.followup.elapsed', undefined, { seconds })}
      </span>
    </div>
  );
}
