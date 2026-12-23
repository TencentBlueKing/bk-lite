'use client';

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
