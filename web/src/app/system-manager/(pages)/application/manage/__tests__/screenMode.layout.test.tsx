import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import type { MenuItem } from '@/types/index';
import AppManageLayout from '../layout';

let pathname = '/system-manager/application/manage/basic';
let search = 'clientId=demo';

vi.mock('next/navigation', () => ({
  usePathname: () => pathname,
  useSearchParams: () => new URLSearchParams(search),
}));

vi.mock('next/link', () => ({
  default: ({
    href,
    children,
  }: {
    href: string;
    children: React.ReactNode;
  }) => <a href={href}>{children}</a>,
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('@/components/icon', () => ({
  default: ({ type }: { type: string }) => <span data-testid={`icon-${type}`} />,
}));

vi.mock('@/components/ellipsis-with-tooltip', () => ({
  default: ({ text }: { text: React.ReactNode }) => <span>{text}</span>,
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({
    clientData: [
      {
        id: '1',
        name: 'demo',
        display_name: '演示应用',
        description: '应用说明',
        url: '/demo',
        is_build_in: true,
      },
      {
        id: '2',
        name: 'cmdb',
        display_name: 'CMDB',
        description: '',
        url: '/cmdb',
        is_build_in: true,
      },
      {
        id: '3',
        name: 'custom-app',
        display_name: 'Custom App',
        description: '',
        url: '/custom',
        is_build_in: false,
      },
    ],
  }),
}));

vi.mock('@/utils/appDisplayName', () => ({
  resolveAppDisplayName: (app: { display_name?: string; name?: string }) =>
    app.display_name || app.name,
}));

vi.mock('@/console-layout', () => ({
  isScreenModeEnabled: (search: URLSearchParams | null) =>
    search?.get('screen') === 'true',
  useScreenAwareRouter: () => ({
    replace: vi.fn(),
    push: vi.fn(),
  }),
}));

const menus: MenuItem[] = [
  {
    name: 'application_manage',
    title: '应用管理',
    url: '/system-manager/application/manage',
    icon: 'app',
    operation: [],
    children: [
      {
        name: 'basic',
        title: '基本信息',
        url: '/system-manager/application/manage/basic',
        icon: 'info',
        operation: [],
      },
      {
        name: 'oauth',
        title: 'OAuth',
        url: '/system-manager/application/manage/oauth',
        icon: 'key',
        operation: [],
      },
    ],
  },
];

vi.mock('@/context/permissions', () => ({
  usePermissions: () => ({ menus }),
}));

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
});

afterEach(() => {
  cleanup();
  search = 'clientId=demo';
  pathname = '/system-manager/application/manage/basic';
});

describe('system-manager application manage screen mode', () => {
  it('keeps the side menu and app select without screen', async () => {
    render(
      <AppManageLayout>
        管理正文
      </AppManageLayout>,
    );

    expect(await screen.findByRole('link', { name: /基本信息/ })).not.toBeNull();
    expect(screen.getByRole('link', { name: /OAuth/ })).not.toBeNull();
    expect(screen.getByLabelText('system.application.title')).not.toBeNull();
    expect(await screen.findByText('演示应用')).not.toBeNull();
    expect(screen.queryByText('Custom App')).toBeNull();
    expect(screen.queryByText('system.application.switchApp')).toBeNull();
    expect(screen.getByText('管理正文')).not.toBeNull();
  });

  it('fills the console workspace so nested menus stay in view', async () => {
    const { container } = render(
      <AppManageLayout>
        管理正文
      </AppManageLayout>,
    );

    expect(await screen.findByText('演示应用')).not.toBeNull();
    expect(container.firstElementChild?.className).toContain(
      'h-[var(--custom-height,calc(100vh-90px))]',
    );
    expect(container.firstElementChild?.className).toContain('overflow-hidden');
    expect(container.firstElementChild?.className).toContain('min-h-0');
  });

  it('hides the side menu in screen mode and keeps the app select', async () => {
    search = 'clientId=demo&screen=true';

    render(
      <AppManageLayout>
        管理正文
      </AppManageLayout>,
    );

    expect(await screen.findByText('管理正文')).not.toBeNull();
    expect(await screen.findByText('演示应用')).not.toBeNull();
    expect(screen.queryByRole('link', { name: /基本信息/ })).toBeNull();
    expect(screen.queryByRole('link', { name: /OAuth/ })).toBeNull();
  });
});
