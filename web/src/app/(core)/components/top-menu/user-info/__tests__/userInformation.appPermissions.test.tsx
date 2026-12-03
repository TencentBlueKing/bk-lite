// @vitest-environment jsdom

import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen } from '@testing-library/react';
import { IntlProvider } from 'react-intl';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('@/utils/request', () => ({
  default: () => ({
    get: vi.fn(),
    post: vi.fn(),
  }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({ clientData: [] }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => ({ refreshUserInfo: vi.fn() }),
}));

vi.mock('@/context/locale', () => ({
  useLocale: () => ({ setLocale: vi.fn() }),
}));

vi.mock('next-auth/react', () => ({
  useSession: () => ({ data: null, update: vi.fn() }),
}));

import UserInformation from '../userInformation';

const messages = {
  'userInfo.roles': '角色权限',
  'userInfo.appPermissions': '应用权限',
  'apps.cmdb': 'CMDB',
  'apps.ops-console': '控制台',
};

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

afterEach(cleanup);

describe('用户信息抽屉应用权限', () => {
  it('does not show console among granted app roles', async () => {
    render(
      <IntlProvider locale="zh" messages={messages}>
        <UserInformation
          visible
          onClose={() => undefined}
          fetchUserInfoAction={async () => ({
            username: 'test1',
            display_name: 'test1',
            email: 'test1@example.com',
            timezone: 'Asia/Shanghai',
            locale: 'zh-Hans',
            role_list: [
              { id: 1, name: 'normal', app: 'cmdb', app_display_name: 'CMDB' },
              { id: 2, name: 'normal', app: 'ops-console', app_display_name: '控制台' },
            ],
          })}
        />
      </IntlProvider>,
    );

    expect(await screen.findByText('CMDB')).toBeTruthy();
    expect(screen.getByText('normal')).toBeTruthy();
    expect(screen.queryByText('控制台')).toBeNull();
  });
});
