import React from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

vi.stubGlobal('ResizeObserver', ResizeObserverStub);

let chromeLayout: 'classic' | 'app-top' = 'classic';
let pathname = '/cmdb/assetOverview';
let search = '';
const effectiveHomepage: {
  entry: { dashboardId: number } | null;
  refresh: () => Promise<void>;
} = {
  entry: null,
  refresh: async () => {},
};

vi.mock('next/navigation', () => ({
  usePathname: () => pathname,
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(search),
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, values?: { name?: string }) => {
      if (values?.name) {
        return `${key}:${values.name}`;
      }
      return fallback || key;
    },
  }),
}));

vi.mock('@/context/permissions', () => ({
  usePermissions: () => ({
    menus: [
      { title: '搜索', url: '/cmdb/assetSearch', name: 'search', icon: 'search-f' },
      { title: '视图', url: '/cmdb/assetOverview', name: 'asset_views', icon: 'mulu' },
    ],
  }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({
    clientData: [
      { name: 'opspilot', display_name: 'OpsPilot', url: '/opspilot', icon: 'opspilot', is_build_in: true },
      { name: 'ops-console', display_name: '控制台', url: '/ops-console', icon: 'ops-console', is_build_in: true },
      { name: 'cmdb', display_name: 'CMDB', url: '/cmdb', icon: 'cmdb', is_build_in: true },
      { name: 'monitor', display_name: '监控中心', url: '/monitor', icon: 'monitor', is_build_in: true },
      { name: 'log', display_name: '日志中心', url: '/log', icon: 'log', is_build_in: true },
      { name: 'alarm', display_name: '告警中心', url: '/alarm', icon: 'alarm', is_build_in: true },
    ],
    appConfigList: [],
    loading: false,
    appConfigLoading: false,
  }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ userId: 'u1' }),
}));

vi.mock('@/context/menus', () => ({
  useMenus: () => ({ configMenus: [], loading: false }),
}));

vi.mock('@/app/module-link/homepage/effective', () => ({
  useEffectiveHomepage: () => effectiveHomepage,
}));

vi.mock('@/hooks/usePortalBranding', () => ({
  usePortalBranding: () => ({ portalName: 'BlueKing Lite', logoUrl: '/logo.png' }),
}));

vi.mock('@/console-layout', async () => {
  const actual = await vi.importActual<typeof import('@/console-layout')>('@/console-layout');
  return {
    ...actual,
    useConsoleLayout: () => ({ layout: chromeLayout, setLayout: vi.fn() }),
  };
});

vi.mock('@/components/icon', () => ({
  default: ({ type, className }: { type: string; className?: string }) => (
    <span data-testid={`icon-${type}`} className={className} />
  ),
}));

vi.mock('@/components/notifications', () => ({
  default: () => <div data-testid="notifications" />,
}));

vi.mock('../user-info', () => ({
  default: () => <div data-testid="user-info" />,
}));

vi.mock('@/app/system-manager/(enterprise)/components/license-reminder', () => ({
  default: {},
}));

import TopMenu from '../index';

afterEach(() => {
  cleanup();
  chromeLayout = 'classic';
  pathname = '/cmdb/assetOverview';
  search = '';
  effectiveHomepage.entry = null;
});

describe('TopMenu chrome layouts', () => {
  it('keeps the app grid in classic layout and shows the current app menu', () => {
    const { container } = render(<TopMenu />);
    const headerGrid = container.querySelector('.grid');
    expect(headerGrid?.className).toContain('grid-cols-[1fr_auto_1fr]');
    expect(headerGrid?.className).not.toContain('auto_minmax');
    expect(screen.getByTestId('classic-app-switcher').textContent).toContain('CMDB');
    expect(screen.getByTestId('icon-cmdb')).toBeTruthy();
    expect(screen.queryByTestId('icon-caidandaohang')).toBeNull();
    expect(screen.getByText('搜索')).toBeTruthy();
    expect(screen.getByText('视图')).toBeTruthy();
  });

  it('opens the classic app list from the current app switcher', async () => {
    render(<TopMenu />);
    fireEvent.mouseEnter(screen.getByTestId('classic-app-switcher'));
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 200));
    });
    expect(screen.getByText('common.appList')).toBeTruthy();
    expect(screen.getByText('监控中心')).toBeTruthy();
  });

  it('lists apps on the top bar and hides the grid in app-top layout', () => {
    chromeLayout = 'app-top';
    render(<TopMenu />);
    expect(screen.queryByTestId('classic-app-switcher')).toBeNull();
    expect(screen.queryByTestId('icon-caidandaohang')).toBeNull();
    expect(screen.getByText('OpsPilot')).toBeTruthy();
    expect(screen.getByText('控制台')).toBeTruthy();
    expect(screen.getByText('CMDB')).toBeTruthy();
    expect(screen.getByText('监控中心')).toBeTruthy();
    expect(screen.getByText('日志中心')).toBeTruthy();
    expect(screen.getByText('告警中心')).toBeTruthy();
    expect(screen.getByTestId('icon-cmdb')).toBeTruthy();
    expect(screen.getByTestId('icon-monitor')).toBeTruthy();
    expect(screen.queryByText('搜索')).toBeNull();
    expect(screen.queryByText('common.more')).toBeNull();
    expect(screen.queryByText('详情')).toBeNull();
    expect(screen.getByRole('link', { name: 'CMDB' }).className).toMatch(/active/);
    expect(screen.getByRole('link', { name: 'CMDB' }).className).toMatch(/text-\[14\.5px\]/);
    expect(screen.getByRole('link', { name: 'CMDB' }).className).toMatch(/font-medium/);
    expect(screen.getByRole('link', { name: 'CMDB' }).className).toMatch(/h-9/);
    expect(screen.getByRole('link', { name: 'CMDB' }).className).toMatch(/rounded-md/);
    expect(screen.getByRole('link', { name: 'CMDB' }).className).not.toMatch(/text-sm/);
    expect(screen.getByRole('link', { name: 'CMDB' }).className).not.toMatch(/text-\[15px\]/);
    expect(screen.getByRole('link', { name: 'CMDB' }).className).not.toMatch(/rounded-\[10px\]/);
    expect(screen.getByTestId('icon-cmdb').className).toMatch(/color-primary/);
    expect(screen.getByRole('link', { name: '监控中心' }).className).not.toMatch(/active/);
    expect(screen.getByRole('link', { name: '监控中心' }).className).toMatch(/text-\[14\.5px\]/);
    expect(screen.getByRole('link', { name: '监控中心' }).className).toMatch(/font-normal/);
    expect(screen.getByRole('link', { name: '监控中心' }).className).toMatch(/h-9/);
    expect(screen.getByRole('link', { name: '监控中心' }).className).not.toMatch(/font-medium/);
    expect(screen.getByRole('link', { name: '监控中心' }).className).not.toMatch(/text-sm/);
    expect(screen.getByRole('link', { name: '监控中心' }).className).not.toMatch(/text-\[15px\]/);
    expect(screen.getByTestId('icon-monitor').className).toMatch(/color-text-3/);
    expect(screen.getByTestId('icon-monitor').className).not.toMatch(/color-primary/);
    expect(document.querySelector('[data-app-strip]')?.className).toMatch(/gap-2\.5/);
    expect(document.querySelector('[data-app-strip]')?.className).not.toMatch(/gap-1[^-.]/);
    expect(document.querySelector('[data-app-strip]')?.className).not.toMatch(/gap-4/);
  });

  it('keeps the stored app-top header on no-permission instead of falling back to classic', () => {
    chromeLayout = 'app-top';
    pathname = '/no-permission';
    render(<TopMenu />);
    expect(screen.queryByTestId('icon-caidandaohang')).toBeNull();
    expect(screen.getByText('CMDB')).toBeTruthy();
    expect(screen.getByText('监控中心')).toBeTruthy();
  });

  it('reserves a 200px brand column in app-top so the app strip aligns with the left rail', () => {
    chromeLayout = 'app-top';
    render(<TopMenu />);
    const brand = screen.getByTestId('app-top-brand');
    expect(brand.style.width).toBe('200px');
    expect(screen.getByText('BlueKing Lite')).toBeTruthy();
    expect(screen.getByAltText('logo')).toBeTruthy();
    expect(screen.getByText('CMDB')).toBeTruthy();
    expect(screen.getByText('监控中心')).toBeTruthy();
  });

  it('can hide portal branding when hideBrand is passed', () => {
    chromeLayout = 'app-top';
    render(<TopMenu hideBrand />);
    expect(screen.queryByText('BlueKing Lite')).toBeNull();
    expect(screen.queryByAltText('logo')).toBeNull();
    expect(screen.queryByTestId('app-top-brand')).toBeNull();
    expect(screen.getByText('CMDB')).toBeTruthy();
  });

  it('forwards screen=true on classic menu links and omits it otherwise', () => {
    render(<TopMenu />);
    expect(screen.getByRole('link', { name: '视图' }).getAttribute('href')).toBe('/cmdb/assetOverview');

    cleanup();
    search = 'screen=true';
    render(<TopMenu />);
    expect(screen.getByRole('link', { name: '视图' }).getAttribute('href')).toBe(
      '/cmdb/assetOverview?screen=true',
    );
    expect(screen.getByRole('link', { name: '搜索' }).getAttribute('href')).toBe(
      '/cmdb/assetSearch?screen=true',
    );
  });

  it('sends the logo to the workbench until an accessible dashboard homepage exists', () => {
    render(<TopMenu />);
    const brand = screen.getByTestId('portal-brand-link');
    expect(brand.getAttribute('href')).toBe('/ops-console/home');
    expect(brand.className).toContain('cursor-pointer');
    expect(brand.getAttribute('target')).toBeNull();
  });

  it('shows the back-to-homepage tooltip on hover without a long delay', async () => {
    effectiveHomepage.entry = { dashboardId: 12 };
    render(<TopMenu />);
    const brand = screen.getByTestId('portal-brand-link');
    expect(brand.getAttribute('href')).toBe('/ops-console/home?dashboard_id=12');
    expect(brand.className).toContain('hover:opacity-80');
    expect(brand.className).not.toContain('hover:bg-');
    expect(screen.queryByRole('tooltip')).toBeNull();

    fireEvent.mouseEnter(brand);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 200));
    });
    expect(screen.getByRole('tooltip').textContent).toContain('opsHomepage.backToHomepage');
  });

  it('forwards screen=true on app-top same-tab app links', () => {
    chromeLayout = 'app-top';
    search = 'screen=true';
    render(<TopMenu />);
    expect(screen.getByRole('link', { name: 'CMDB' }).getAttribute('href')).toBe(
      '/cmdb/assetSearch?screen=true',
    );
  });
});
