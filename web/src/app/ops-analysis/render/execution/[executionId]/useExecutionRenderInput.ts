import { useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import { useDashboardSubscriptionApi } from '@/app/ops-analysis/api/dashboardSubscription';
import { emitDashboardRenderSignal } from '@/app/ops-analysis/renderContract';
import type { DashboardExecutionRenderInput } from '@/app/ops-analysis/types/dashboardSubscription';

export function useExecutionRenderInput(
  executionId: number,
  initialRenderInput: DashboardExecutionRenderInput | null,
) {
  const { getExecutionRenderInput } = useDashboardSubscriptionApi();
  const [renderInput, setRenderInput] =
    useState<DashboardExecutionRenderInput | null>(initialRenderInput);
  const failedRef = useRef(false);

  useCurrentEffect(({ guard, isCurrent }) => {
    if (initialRenderInput) {
      setRenderInput(initialRenderInput);
      return;
    }
    getExecutionRenderInput(executionId)
      .then(guard((input) => { setRenderInput(input); }))
      .catch(() => {
        if (!isCurrent() || failedRef.current) return;
        failedRef.current = true;
        emitDashboardRenderSignal({
          type: 'report-failed',
          dashboardId: String(executionId),
          widgets: [],
          error: 'Render input load failed',
        });
      });
  }, [executionId, getExecutionRenderInput, initialRenderInput]);

  return { renderInput, failedRef };
}
