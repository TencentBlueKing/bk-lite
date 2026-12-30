'use client';

import {
  createContext,
  Suspense,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  type ReactNode,
} from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { isTauriApp } from '@/utils/tauriFetch';
import {
  MOBILE_ROOT_ROUTES,
  mobileRouteLocation,
  normalizeMobilePathname,
  reduceMobileRouteStack,
} from '@/navigation/route-stack';

interface MobileNavigationContextValue {
  back: (fallbackHref: string) => void;
}

interface MobileBackOptions {
  fallbackHref: string;
  onBeforeBack?: () => boolean;
}

const MobileNavigationContext = createContext<MobileNavigationContextValue | null>(null);
const ROOT_ROUTES = MOBILE_ROOT_ROUTES;

export function shouldEnableNativeBackGesture(pathname: string) {
  if (pathname === '/conversation' || ROOT_ROUTES.has(pathname)) return false;
  return pathname === '/conversations'
    || pathname === '/search'
    || pathname.startsWith('/todo/')
    || pathname.startsWith('/monitor/')
    || pathname.startsWith('/assets/')
    || pathname.startsWith('/workbench/')
    || pathname.startsWith('/profile/');
}

function getPathname(href: string) {
  return href.split(/[?#]/, 1)[0] || '/';
}

function MobileNavigationProviderInner({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const router = useRouter();
  const routeStackRef = useRef<string[]>([]);
  const popStatePendingRef = useRef(false);
  const historyReplacePendingRef = useRef(false);
  const location = mobileRouteLocation(pathname, searchParams.toString() ? `?${searchParams.toString()}` : '');

  useEffect(() => {
    if (!isTauriApp()) return;

    let active = true;
    const normalizedPathname = normalizeMobilePathname(pathname);
    const enabled = shouldEnableNativeBackGesture(normalizedPathname);
    void import('@tauri-apps/api/core')
      .then(({ invoke }) => {
        if (!active) return;
        return invoke('set_back_forward_navigation_gestures', { enabled });
      })
      .catch((error) => {
        console.error('Failed to configure native back gesture:', error);
      });

    return () => {
      active = false;
    };
  }, [pathname]);

  useLayoutEffect(() => {
    const markPopState = () => {
      popStatePendingRef.current = true;
    };
    const originalPushState = history.pushState.bind(history);
    const originalReplaceState = history.replaceState.bind(history);
    history.pushState = ((...args: Parameters<History['pushState']>) => {
      historyReplacePendingRef.current = false;
      return originalPushState(...args);
    }) as History['pushState'];
    history.replaceState = ((...args: Parameters<History['replaceState']>) => {
      historyReplacePendingRef.current = true;
      return originalReplaceState(...args);
    }) as History['replaceState'];

    window.addEventListener('popstate', markPopState);
    return () => {
      window.removeEventListener('popstate', markPopState);
      history.pushState = originalPushState;
      history.replaceState = originalReplaceState;
    };
  }, []);

  useEffect(() => {
    routeStackRef.current = reduceMobileRouteStack(routeStackRef.current, location, {
      popState: popStatePendingRef.current,
      replace: historyReplacePendingRef.current,
    });
    popStatePendingRef.current = false;
    historyReplacePendingRef.current = false;
  }, [location]);

  const back = useCallback((fallbackHref: string) => {
    const stack = routeStackRef.current;
    if (stack.length > 1) {
      router.back();
      return;
    }

    const fallbackPathname = getPathname(fallbackHref);
    routeStackRef.current = [fallbackPathname];
    router.replace(fallbackHref);
  }, [router]);

  const value = useMemo(() => ({ back }), [back]);

  return (
    <MobileNavigationContext.Provider value={value}>
      {children}
    </MobileNavigationContext.Provider>
  );
}

function MobileNavigationFallback({ children }: { children: ReactNode }) {
  const router = useRouter();
  const back = useCallback((fallbackHref: string) => {
    if (typeof window !== 'undefined' && window.history.length > 1) {
      router.back();
      return;
    }
    router.replace(fallbackHref);
  }, [router]);
  const value = useMemo(() => ({ back }), [back]);
  return (
    <MobileNavigationContext.Provider value={value}>
      {children}
    </MobileNavigationContext.Provider>
  );
}

export function MobileNavigationProvider({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<MobileNavigationFallback>{children}</MobileNavigationFallback>}>
      <MobileNavigationProviderInner>{children}</MobileNavigationProviderInner>
    </Suspense>
  );
}

export function useMobileBack({ fallbackHref, onBeforeBack }: MobileBackOptions) {
  const navigation = useContext(MobileNavigationContext);
  if (!navigation) {
    throw new Error('useMobileBack must be used within MobileNavigationProvider');
  }

  return useCallback(() => {
    if (onBeforeBack?.()) return;
    navigation.back(fallbackHref);
  }, [fallbackHref, navigation, onBeforeBack]);
}
