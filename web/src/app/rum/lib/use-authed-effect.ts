'use client';

import { useCallback, useState } from 'react';
import type { useRumQueries } from '@/app/rum/api';
import useCurrentEffect from '@/hooks/useCurrentEffect';

/**
 * Run a RUM list/detail fetch only after the shared API client has a token.
 * Ignore in-flight results when the effect is cancelled (Strict Mode / filter change).
 */
export function useRumAuthedEffect(
  authReady: boolean,
  effect: (isCancelled: () => boolean) => void,
  deps: readonly unknown[],
): void {
  useCurrentEffect(({ isCurrent }) => {
    if (!authReady) return undefined;
    effect(() => !isCurrent());
  }, [authReady, ...deps]);
}

interface PageLoad<T> {
  request: () => Promise<T>;
  onSuccess: (data: T) => void;
  onFailure: () => void;
  enabled?: boolean;
}

// 自动请求只回写当前筛选结果。手动刷新由调用方等待，保留原来的完成时机。
export function useRumPageLoad<T>(
  authReady: boolean,
  { request, onSuccess, onFailure, enabled = true }: PageLoad<T>,
  deps: readonly unknown[],
) {
  const [pending, setPending] = useState(true);
  const load = useCallback(async () => {
    if (!enabled) return;
    setPending(true);
    try {
      onSuccess(await request());
    } catch {
      onFailure();
    } finally {
      setPending(false);
    }
  }, deps);

  useRumAuthedEffect(authReady, (isCancelled) => {
    if (!enabled) return;
    setPending(true);
    void request()
      .then((data) => {
        if (!isCancelled()) onSuccess(data);
      })
      .catch(() => {
        if (!isCancelled()) onFailure();
      })
      .finally(() => {
        if (!isCancelled()) setPending(false);
      });
  }, deps);

  return { pending, load };
}

export function useRumApplicationNames(
  authReady: boolean,
  listApplications: ReturnType<typeof useRumQueries>['listApplications'],
) {
  const [apps, setApps] = useState<string[]>([]);
  useRumAuthedEffect(authReady, (isCancelled) => {
    void listApplications(true)
      .then((items) => {
        if (!isCancelled()) setApps(items.map((item) => item.application).filter(Boolean));
      })
      .catch(() => {
        if (!isCancelled()) setApps([]);
      });
  }, [listApplications]);
  return apps;
}
