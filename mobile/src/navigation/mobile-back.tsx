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
  EMPTY_MOBILE_ROUTE_HISTORY,
  MOBILE_ROOT_ROUTES,
  canMobileRouteHistoryGoBack,
  mobileRouteLocation,
  normalizeMobilePathname,
  reduceMobileRouteHistory,
  type MobileRouteHistory,
} from '@/navigation/route-stack';
import {
  consumeMobileReplaceIntent,
  markNextMobileReplace,
} from '@/navigation/replace-intent';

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

const ROUTE_HISTORY_INDEX_KEY = '__bkMobileRouteIndex';

function readStampedRouteHistoryIndex() {
  if (typeof window === 'undefined') return null;
  const state = window.history.state;
  if (!state || typeof state !== 'object') return null;
  const stamped = (state as Record<string, unknown>)[ROUTE_HISTORY_INDEX_KEY];
  return typeof stamped === 'number' ? stamped : null;
}

function stampRouteHistoryIndex(index: number) {
  if (typeof window === 'undefined') return;
  const state = window.history.state;
  const current = state && typeof state === 'object' ? state as Record<string, unknown> : {};
  if (current[ROUTE_HISTORY_INDEX_KEY] === index) return;
  window.history.replaceState({ ...current, [ROUTE_HISTORY_INDEX_KEY]: index }, '');
}

function MobileNavigationProviderInner({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const router = useRouter();
  const routeHistoryRef = useRef<MobileRouteHistory>(EMPTY_MOBILE_ROUTE_HISTORY);
  const popStatePendingRef = useRef(false);
  const popIndexRef = useRef<number | null>(null);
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
      popIndexRef.current = readStampedRouteHistoryIndex();
    };

    window.addEventListener('popstate', markPopState);
    return () => {
      window.removeEventListener('popstate', markPopState);
    };
  }, []);

  useLayoutEffect(() => {
    routeHistoryRef.current = reduceMobileRouteHistory(routeHistoryRef.current, location, {
      popState: popStatePendingRef.current,
      popIndex: popStatePendingRef.current ? popIndexRef.current : null,
      replace: consumeMobileReplaceIntent(location),
    });
    popStatePendingRef.current = false;
    popIndexRef.current = null;
    stampRouteHistoryIndex(routeHistoryRef.current.index);
  }, [location]);

  const back = useCallback((fallbackHref: string) => {
    if (canMobileRouteHistoryGoBack(routeHistoryRef.current)) {
      router.back();
      return;
    }

    const fallbackPathname = getPathname(fallbackHref);
    routeHistoryRef.current = { entries: [fallbackPathname], index: 0 };
    markNextMobileReplace(fallbackHref);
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
