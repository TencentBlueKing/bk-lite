'use client';

import '@/utils/antdPortalCleanup';
import '@ant-design/v5-patch-for-react-19';
import { useEffect, useLayoutEffect, useState, useMemo } from 'react';
import Script from 'next/script';
import { useRouter, usePathname, useSearchParams } from 'next/navigation';
import { AntdRegistry } from '@ant-design/nextjs-registry';
import { SessionProvider, useSession } from 'next-auth/react';
import { LocaleProvider } from '@/context/locale';
import { useTranslation } from '@/utils/i18n';
import { ThemeBootstrap, ThemeProvider, useThemeTokens } from '@/theme';
import {
  ConsoleLayoutBootstrap,
  ConsoleLayoutProvider,
  isScreenModeEnabled,
  shouldHideConsoleChrome,
  shouldHideConsoleTopNav,
  shouldShowAppTopSideNav,
  syncScreenModePersistence,
  useConsoleLayout,
  withScreenQuery,
} from '@/console-layout';
import { isDashboardHomepagePath } from '@/app/module-link/homepage/landing';
import { useMenus } from '@/context/menus';
import { useClientData } from '@/context/client';
import { usePermissions } from '@/context/permissions';
import AuthProvider, { useAuth } from '@/context/auth';
import TopMenu from '@/app/(core)/components/top-menu';
import AppTopSideNav from '@/app/(core)/components/app-top-side-nav';
import { Watermark, message } from 'antd';
import Spin from '@/components/spin';
import { portalBrandingDefaults, usePortalBranding } from '@/hooks/usePortalBranding';
import { watermarkFontColor } from '@/utils/watermarkPaint';
import { HTML_LANG_BOOTSTRAP_SCRIPT } from '@/utils/htmlLang';
import { getProfessionalDashboardPermissionPath } from '@bk-lite/monitor-navigation';
import { isProfessionalDashboardRoute } from '@/app/routeScope';
import '@/styles/globals.css';
import '@/utils/antdConfig';
import WithSideMenuLayout from '@/components/sub-layout';
import { isPathCoveredByMenus, shouldRenderSecondLayerMenu } from '@/utils/menuHelpers';
import {
  PORTAL_TAB_TITLE_BOOTSTRAP_SCRIPT,
  resolvePortalTabTitle,
} from '@/utils/portalTabTitle';
import { resolveAppDisplayName } from '@/utils/appDisplayName';
import { isSessionExpiredState } from '@/utils/sessionExpiry';
import { isModuleLinkRoute, PORTAL_HOME_PATH } from '@/utils/route';
import { useUserInfoContext } from '@/context/userInfo';
import { OrgScopeContent } from '@/app/(core)/OrgScopeContent';
import { RouteScopedLayout } from '@/app/routeScopedLayout';
import RumBootstrap from '@/app/(core)/components/rum-bootstrap';
import dynamic from 'next/dynamic';

const GlobalWebchat = dynamic(
  () => import('@/app/(core)/components/global-webchat'),
  { ssr: false },
);

const Loader = () => <Spin fullscreen />;

const applyWatermarkTemplate = (template: string, variables: Record<string, string>) => {
  return template.replace(/\$\{([a-zA-Z0-9_]+)\}/g, (match, key) => variables[key] ?? match);
};

const PortalBrandingHead = () => {
  const { faviconUrl } = usePortalBranding();

  useEffect(() => {
    const head = document.head;
    let faviconLink = head.querySelector('link[data-portal-favicon="true"]') as HTMLLinkElement | null;

    if (!faviconLink) {
      faviconLink = document.createElement('link');
      faviconLink.rel = 'icon';
      faviconLink.setAttribute('data-portal-favicon', 'true');
      head.appendChild(faviconLink);
    }

    faviconLink.type = 'image/png';
    faviconLink.href = faviconUrl || portalBrandingDefaults.faviconUrl;
  }, [faviconUrl]);

  return null;
};

/**
 * Owns document.title after hydration.
 * Bootstrap script sets the cached title first; React's default <title> would otherwise
 * overwrite it with "BlueKing Lite" before useEffect runs (visible flicker).
 */
const PortalTabTitle = () => {
  const pathname = usePathname();
  const { clientData, appConfigList, loading: clientLoading, appConfigLoading } = useClientData();
  const { portalName, ready: brandingReady } = usePortalBranding();
  const { t } = useTranslation();
  const [title, setTitle] = useState(() => {
    if (typeof window === 'undefined') {
      return portalBrandingDefaults.portalName;
    }

    // Match bootstrap script / session cache on the very first client render so React
    // hydration does not briefly force the default "BlueKing Lite" title into the tab.
    const cachedTitle = resolvePortalTabTitle({
      pathname: window.location.pathname,
      portalName: portalBrandingDefaults.portalName,
      brandingReady: false,
      apps: [],
      clientsLoading: true,
      slogan: 'AI-Native Lightweight O&M Platform',
      fallbackPortalName: portalBrandingDefaults.portalName,
    });

    if (cachedTitle) {
      return cachedTitle;
    }

    if (document.title && document.title !== portalBrandingDefaults.portalName) {
      return document.title;
    }

    return portalBrandingDefaults.portalName;
  });

  useLayoutEffect(() => {
    const apps = (appConfigList.length > 0 ? appConfigList : clientData).map((app) => ({
      ...app,
      display_name: resolveAppDisplayName(app, t),
    }));
    const nextTitle = resolvePortalTabTitle({
      pathname,
      portalName: portalName || portalBrandingDefaults.portalName,
      brandingReady,
      apps,
      clientsLoading: clientLoading || appConfigLoading,
      slogan: t('common.portalSlogan', 'AI-Native Lightweight O&M Platform'),
      fallbackPortalName: portalBrandingDefaults.portalName,
    });

    if (!nextTitle) {
      return;
    }

    document.title = nextTitle;
    setTitle((current) => (current === nextTitle ? current : nextTitle));
  }, [
    appConfigList,
    appConfigLoading,
    brandingReady,
    clientData,
    clientLoading,
    pathname,
    portalName,
    t,
  ]);

  return <title suppressHydrationWarning>{title}</title>;
};

const LayoutWithProviders = ({ children }: { children: React.ReactNode }) => {
  const { loading: permissionsLoading, hasPermission, menus } = usePermissions();
  const { data: session, status } = useSession();
  const { isAuthenticated: authContextAuthenticated } = useAuth();
  const { loading: menusLoading, configMenus } = useMenus();
  const {
    username,
    displayName,
    loading: userInfoLoading,
    scopeKey,
  } = useUserInfoContext();
  const { portalName, watermarkEnabled, watermarkText } = usePortalBranding();
  const themeTokens = useThemeTokens();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const { layout: storedChromeLayout } = useConsoleLayout();
  const [isAllowed, setIsAllowed] = useState(false);
  const isAuthenticated = authContextAuthenticated
    && !(session?.user as any)?.temporary_pwd;
  const isAuthLoading = status === 'loading' && !authContextAuthenticated;

  const authPaths = ['/auth/signin', '/auth/signout', '/auth/signin/login-auth-result'];
  const excludedPaths = ['/no-permission', '/no-found', '/', ...authPaths];
  const hasResolvedPathname = pathname !== null;
  const isAuthRoute = Boolean(pathname && authPaths.includes(pathname));
  // 仪表盘登录首页忽略 screen=true，始终保留平台顶栏。
  const isDashboardHomepage = isDashboardHomepagePath(pathname, searchParams);
  const screenMode = isScreenModeEnabled(searchParams)
    && !isDashboardHomepage;
  const hidePathChrome = shouldHideConsoleTopNav(pathname);
  const hideConsoleChrome = shouldHideConsoleChrome(pathname, screenMode);
  const isDashboardRoute = isProfessionalDashboardRoute(pathname);
  const isResponsiveAppRoute = pathname?.startsWith('/apm') || isDashboardRoute;
  const isDashboardShareRoute = pathname?.startsWith('/ops-analysis/share/');
  const isScreenDisplayRoute = pathname?.startsWith('/ops-analysis/display/');
  const isDashboardRenderRoute = pathname?.startsWith(
    '/ops-analysis/render/execution/',
  );
  const isStandaloneDashboardRoute = (
    isDashboardShareRoute || isDashboardRenderRoute || isScreenDisplayRoute
  );
  // 仪表盘登录首页也锁定全幅视口：去掉 main 的 p-3 灰边，画布贴边铺满（与裸工作台一致）。
  const lockConsoleViewport = hidePathChrome || isDashboardShareRoute || isScreenDisplayRoute || isDashboardHomepage;
  const lockPageStatusViewport = pathname === '/no-permission' || pathname === '/no-found';
  const lockPortalHomeScroll = (
    pathname === PORTAL_HOME_PATH
    && !isDashboardHomepage
    && !screenMode
  );
  const isLoading = isAuthLoading || (
    isAuthenticated
    && (
      isDashboardRenderRoute
        ? userInfoLoading || !username
        : ((permissionsLoading || menusLoading) && menus.length === 0)
    )
  );

  const shouldRenderMenu = useMemo(() => {
    if (
      screenMode
      || pathname?.startsWith('/ops-console')
      || isDashboardRoute
      || isStandaloneDashboardRoute
    ) {
      return false;
    }
    return shouldRenderSecondLayerMenu(pathname, menus);
  }, [
    pathname,
    menus,
    screenMode,
    isDashboardRoute,
    isStandaloneDashboardRoute,
  ]);

  const showAppTopSide = !screenMode && shouldShowAppTopSideNav(storedChromeLayout, pathname, menus);

  useEffect(() => {
    const checkPermission = async () => {
      if (isSessionExpiredState()) {
        setIsAllowed(true);
        return;
      }

      if ((pathname && authPaths.includes(pathname)) || !isAuthenticated) {
        setIsAllowed(true);
        return;
      }

      if (permissionsLoading || menusLoading) {
        return;
      }

      if (
        (pathname && excludedPaths.includes(pathname))
        || isStandaloneDashboardRoute
        || isModuleLinkRoute(pathname)
      ) {
        setIsAllowed(true);
        return;
      }

      const permissionPath = getProfessionalDashboardPermissionPath(pathname) || pathname;

      if (permissionPath && isPathCoveredByMenus(permissionPath, configMenus)) {
        if (hasPermission(permissionPath)) {
          setIsAllowed(true);
        } else {
          setIsAllowed(false);
          router.replace(withScreenQuery('/no-permission', screenMode));
        }
      } else {
        setIsAllowed(false);
        router.replace(withScreenQuery('/no-found', screenMode));
      }
    };

    checkPermission();
  }, [
    permissionsLoading,
    menusLoading,
    pathname,
    isAuthenticated,
    status,
    session,
    router,
    configMenus,
    hasPermission,
    isStandaloneDashboardRoute,
    screenMode,
  ]);

  useEffect(() => {
    if (typeof window === 'undefined' || !pathname) {
      return;
    }
    const search = searchParams?.toString();
    const result = syncScreenModePersistence({
      pathname,
      search: search ? `?${search}` : '',
      isAuthRoute,
      storage: window.sessionStorage,
    });
    if (result.restoreHref) {
      router.replace(result.restoreHref);
    }
  }, [pathname, searchParams, isAuthRoute, router]);

  // Show password expiry reminder after login redirect
  useEffect(() => {
    if (isAuthenticated && !isAuthRoute) {
      const reminder = sessionStorage.getItem('password_expiry_reminder');
      if (reminder) {
        sessionStorage.removeItem('password_expiry_reminder');
        message.warning(reminder, 8);
      }
    }
  }, [isAuthenticated, isAuthRoute]);

  const watermarkContent = useMemo(() => {
    const today = new Date().toISOString().slice(0, 10);
    return applyWatermarkTemplate(watermarkText || portalBrandingDefaults.watermarkText, {
      portalName: portalName || portalBrandingDefaults.portalName,
      username: username || (session?.user as any)?.username || 'admin',
      chname: displayName || (session?.user as any)?.username || 'admin',
      email: ((session?.user as any)?.email as string | undefined) || 'admin@bklite.local',
      phone: '13800138000',
      date: today,
    });
  }, [displayName, portalName, session, username, watermarkText]);

  if (
    isLoading
    || (
      isAuthenticated
      && !isAllowed
      && pathname
      && !excludedPaths.includes(pathname)
      && !isStandaloneDashboardRoute
      && !isModuleLinkRoute(pathname)
      && !isLoading
    )
  ) {
    return <Loader />;
  }

  const layoutContent = (
    <div className={`flex flex-col pr-[var(--bk-webchat-dock-width)] transition-[padding-right] duration-200 ease-out ${lockConsoleViewport || lockPortalHomeScroll || lockPageStatusViewport ? 'h-screen overflow-hidden' : screenMode ? 'h-screen overflow-x-hidden' : showAppTopSide ? 'h-screen overflow-x-auto overflow-y-hidden' : 'min-h-screen'} ${!isAuthRoute && !isResponsiveAppRoute && !screenMode ? 'min-w-[1280px]' : ''}`}>
      {isAuthenticated && hasResolvedPathname && !isAuthRoute && !hideConsoleChrome && (
        <header className="sticky top-0 left-0 right-0 z-20 flex shrink-0 items-center justify-between border-b border-[var(--color-border-1)] bg-[var(--color-bg)]">
          <TopMenu />
        </header>
      )}
      <div className={showAppTopSide ? 'flex min-h-0 min-w-0 flex-1' : 'contents'}>
        {showAppTopSide && (
          <AppTopSideNav menus={menus} pathname={pathname} />
        )}
        <main
          className={`main-content flex-1 flex text-sm ${
            lockConsoleViewport
              ? 'min-h-0 overflow-hidden p-0'
              : screenMode
                ? 'min-h-0 min-w-0 h-full flex-1 flex-col p-0'
                : showAppTopSide ? 'min-h-0 min-w-0 flex-col py-3 pr-3' : lockPortalHomeScroll ? 'min-h-0 min-w-0 flex-1 flex-col overflow-y-auto p-0' : lockPageStatusViewport ? 'min-h-0 min-w-0 flex-1 flex-col overflow-hidden p-3' : 'p-3'
          } ${isDashboardShareRoute ? 'min-h-0 overflow-hidden' : ''} ${!isAuthenticated || isAuthRoute || lockConsoleViewport ? 'h-screen' : ''}`}
          style={
            screenMode
              ? { ['--custom-height' as string]: '100%' }
              : showAppTopSide
                // 应用顶栏不能用 100%：中间层高度不定时百分比会回落成 content 高度，侧栏/主卡撑不满
                ? { ['--custom-height' as string]: 'calc(100vh - 82px)' }
                : undefined
          }
        >
          {showAppTopSide ? (
            <div className="flex h-full min-h-0 min-w-0 w-full flex-1 flex-col overflow-x-auto overflow-y-hidden pl-3">
              {shouldRenderMenu ? (
                <WithSideMenuLayout
                  layoutType="segmented"
                  menuLevel={1}
                >
                  <OrgScopeContent scopeKey={scopeKey}>
                    {children}
                  </OrgScopeContent>
                </WithSideMenuLayout>
              ) : (
                <div className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
                  <OrgScopeContent scopeKey={scopeKey}>
                    {children}
                  </OrgScopeContent>
                </div>
              )}
            </div>
          ) : shouldRenderMenu ? (
            <WithSideMenuLayout
              layoutType="segmented"
              menuLevel={1}
            >
              <OrgScopeContent scopeKey={scopeKey}>
                {children}
              </OrgScopeContent>
            </WithSideMenuLayout>
          ) : screenMode ? (
            <div
              data-console-screen-workspace="true"
              className="flex h-full min-h-0 min-w-0 w-full flex-col overflow-auto"
            >
              <OrgScopeContent scopeKey={scopeKey}>
                {children}
              </OrgScopeContent>
            </div>
          ) : lockPortalHomeScroll ? (
            <OrgScopeContent
              scopeKey={scopeKey}
              className="flex min-h-full w-full flex-col"
            >
              {children}
            </OrgScopeContent>
          ) : (
            <OrgScopeContent scopeKey={scopeKey}>
              {children}
            </OrgScopeContent>
          )}
        </main>
      </div>
    </div>
  );

  if (!isAuthenticated || !watermarkEnabled || isDashboardRenderRoute) {
    return (
      <>
        {layoutContent}
        {isAuthenticated && !isAuthRoute && !screenMode && <GlobalWebchat />}
      </>
    );
  }

  return (
    <>
      <Watermark
        content={watermarkContent}
        gap={[160, 160]}
        rotate={-22}
        zIndex={20}
        style={{ overflow: 'visible' }}
        font={{
          color: watermarkFontColor(themeTokens),
          fontSize: 13,
        }}
      >
        {layoutContent}
      </Watermark>
      {isAuthenticated && !isAuthRoute && !screenMode && <GlobalWebchat />}
    </>
  );
};

const StandardRouteLayout = ({ children }: { children: React.ReactNode }) => (
  <>
    <PortalTabTitle />
    <LayoutWithProviders>{children}</LayoutWithProviders>
  </>
);

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <ThemeBootstrap />
        <ConsoleLayoutBootstrap />
        <script dangerouslySetInnerHTML={{ __html: HTML_LANG_BOOTSTRAP_SCRIPT }} />
        {/* Tab title is owned by bootstrap script + PortalTabTitle (avoid a second React <title> overwrite). */}
        <script dangerouslySetInnerHTML={{ __html: PORTAL_TAB_TITLE_BOOTSTRAP_SCRIPT }} />
        <link rel="icon" href="/logo-site.png" type="image/png" data-portal-favicon="true" />
        <Script src="/iconfont.js" strategy="afterInteractive"/>
        {/* 企业品牌映射必须在 hydration 前加载；src 保持稳定，避免 SSR/客户端生成不同地址。 */}
        <Script src="/__enterprise-brands.js" strategy="beforeInteractive" />
      </head>
      <body>
        <AntdRegistry>
          {/* 全局 Context Provider 配置 */}
          <SessionProvider refetchInterval={30 * 60} refetchOnWindowFocus={false}>
            <RumBootstrap />
            <LocaleProvider>
              <ThemeProvider>
                <ConsoleLayoutProvider>
                  <AuthProvider>
                    <PortalBrandingHead />
                    <RouteScopedLayout StandardLayout={StandardRouteLayout}>
                      {children}
                    </RouteScopedLayout>
                  </AuthProvider>
                </ConsoleLayoutProvider>
              </ThemeProvider>
            </LocaleProvider>
          </SessionProvider>
        </AntdRegistry>
      </body>
    </html>
  );
}
