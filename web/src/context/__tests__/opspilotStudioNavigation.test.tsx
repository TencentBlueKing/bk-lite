import { renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import menus from '@/app/opspilot/constants/menu.json';
import { getVisibleFirstLayerMenus } from '@/console-layout/resolve';
import { PermissionsProvider, usePermissions } from '@/context/permissions';
import { getDeepestMatchedMenuItems } from '@/utils/menuHelpers';

const { get, config } = vi.hoisted(() => ({
  get: vi.fn(),
  config: { configMenus: [] as unknown[], loading: false },
}));

vi.mock('next/navigation', () => ({ usePathname: () => '/opspilot' }));
vi.mock('@/context/menus', () => ({ useMenus: () => config }));
vi.mock('@/utils/request', () => ({ default: () => ({ get, isLoading: false }) }));

const studio = '/opspilot/studio';
const skill = '/opspilot/skill';
const settings = studio + '/detail/settings';

async function loadMenus(grants: string[], custom?: unknown[]) {
  get.mockImplementation(async (url: string) => url.includes('get_user_menus')
    ? grants.map(name => ({ name, operation: ['View', 'Edit'] }))
    : { is_build_in: !custom, menus: custom });
  const { result } = renderHook(usePermissions, { wrapper: PermissionsProvider });
  await waitFor(() => expect(result.current.loading).toBe(false));
  return result.current;
}

describe('OpsPilot workbench navigation', () => {
  it.each(['zh', 'en'] as const)('hides the %s menu without losing direct access or detail links', async (locale) => {
    config.configMenus = menus[locale];
    const { menus: items, permissions, hasPermission } = await loadMenus(['bot_list', 'bot_settings', 'skill_list']);

    expect(getVisibleFirstLayerMenus(items).map(item => item.url)).toEqual([skill]);
    expect(permissions[studio]).toEqual(['View', 'Edit']);
    expect(hasPermission(settings)).toBe(true);
    expect(hasPermission(studio + '/chat')).toBe(true);
    expect(getDeepestMatchedMenuItems(items, settings).map(item => item.url)).toEqual([settings]);
  });

  it('does not give a user without the workbench grant access through a bookmark', async () => {
    config.configMenus = menus.zh;
    const { hasPermission } = await loadMenus(['skill_list']);
    expect(hasPermission(studio)).toBe(false);
    expect(hasPermission(settings)).toBe(false);
  });

  it('keeps the only granted page reachable without showing a navigation item', async () => {
    config.configMenus = menus.zh;
    const { menus: items, hasPermission } = await loadMenus(['bot_list']);
    expect(getVisibleFirstLayerMenus(items)).toEqual([]);
    expect(hasPermission(studio)).toBe(true);
    expect(hasPermission(skill)).toBe(false);
  });

  it('retargets a custom folder and hides folders with no visible children', async () => {
    config.configMenus = menus.zh;
    const workbench = { name: 'bot_list', url: studio + '/?tab=all', icon: 'workbench' };
    const agent = { name: 'skill_list', url: skill, icon: 'agent' };
    const { menus: items, hasPermission } = await loadMenus(['bot_list', 'skill_list'], [
      { name: 'mixed', children: [workbench, agent] },
      { name: 'only', children: [workbench] },
    ]);
    expect(getVisibleFirstLayerMenus(items)).toMatchObject([{ name: 'mixed', url: skill, icon: 'agent' }]);
    expect(items[0].children?.filter(item => !item.isNotMenuItem)).toMatchObject([agent]);
    expect(hasPermission(studio)).toBe(true);
  });
});
