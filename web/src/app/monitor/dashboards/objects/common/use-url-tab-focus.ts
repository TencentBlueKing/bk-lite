'use client';

import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';

export function useUrlTabFocus<T extends string>(
  queryKey: string,
  resolveTab: (requested: string | null, focus: string | null) => T
) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tabFromUrl = resolveTab(searchParams.get(queryKey), searchParams.get('focus'));
  const [tab, setTab] = useState<T>(tabFromUrl);

  useEffect(() => {
    setTab(tabFromUrl);
  }, [tabFromUrl]);

  const selectTab = (next: T, anchor?: string) => {
    setTab(next);
    const params = new URLSearchParams(searchParams.toString());
    params.set(queryKey, next);
    if (anchor) params.set('focus', anchor);
    else params.delete('focus');
    router.replace(`?${params.toString()}`, { scroll: false });
  };

  return { tab, selectTab, searchParams, router };
}
