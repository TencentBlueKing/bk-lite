import { describe, expect, it } from 'vitest';
import {
  canEnterAppManage,
  enterableManageApps,
  manageAppSwitchHref,
} from '@/app/system-manager/utils/manageAppSwitch';
import type { ClientData } from '@/types/index';

const app = (overrides: Partial<ClientData>): ClientData => ({
  id: '1',
  name: 'cmdb',
  display_name: 'CMDB',
  description: '',
  url: '/cmdb',
  is_build_in: true,
  ...overrides,
});

describe('manageAppSwitchHref', () => {
  it('keeps the section path and replaces the app id with the selected app', () => {
    const next = manageAppSwitchHref(
      '/system-manager/application/manage/role',
      'id=12&clientId=cmdb&screen=true',
      'monitor',
      '34',
    );
    const [path, search] = next.split('?');
    const params = new URLSearchParams(search);

    expect(path).toBe('/system-manager/application/manage/role');
    expect(params.get('clientId')).toBe('monitor');
    expect(params.get('id')).toBe('34');
    expect(params.get('screen')).toBe('true');
    expect([...params.keys()].sort()).toEqual(['clientId', 'id', 'screen']);
  });

  it('keeps data and custom menu sections', () => {
    expect(
      new URLSearchParams(
        manageAppSwitchHref(
          '/system-manager/application/manage/data',
          'clientId=cmdb',
          'log',
        ).split('?')[1],
      ).get('clientId'),
    ).toBe('log');
    expect(
      manageAppSwitchHref(
        '/system-manager/application/manage/menu',
        'clientId=cmdb',
        'log',
      ).startsWith('/system-manager/application/manage/menu?'),
    ).toBe(true);
  });
});

describe('enterableManageApps', () => {
  it('keeps apps that can enter manage today', () => {
    const apps = enterableManageApps([
      app({ name: 'cmdb', is_build_in: true }),
      app({ id: '2', name: 'custom', display_name: 'Custom', is_build_in: false }),
      app({ id: '3', name: 'ops-console', display_name: 'Ops Console', is_build_in: true }),
    ]);

    expect(apps.map((item) => item.name)).toEqual(['cmdb']);
    expect(canEnterAppManage({ name: 'custom', is_build_in: false })).toBe(false);
  });
});
