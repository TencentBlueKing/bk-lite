'use client';

import { useMemo } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import {
  dashboardModeOptions,
  resolveObjectDashboardMode,
  writeObjectDashboardMode
} from '../../shared/utils/pro-dashboard';

export function useDashboardSwitcher(object: string) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const layout = resolveObjectDashboardMode(object, new URLSearchParams(searchParams.toString()));
  const instanceIdKeys = useMemo(
    () => (searchParams.get('instance_id_keys') || 'instance_id').split(',').filter(Boolean),
    [searchParams]
  );

  const onChange = (mode: string) => {
    if (mode === layout || (mode !== 'category' && mode !== 'dashboard' && mode !== 'metrics')) return;
    const params = writeObjectDashboardMode(new URLSearchParams(searchParams.toString()), mode);
    router.replace(`?${params.toString()}`, { scroll: false });
  };

  return {
    layout,
    instanceIdKeys,
    viewSwitcher: { mode: layout, onChange, control: 'pill' as const, options: dashboardModeOptions(object) }
  };
}
