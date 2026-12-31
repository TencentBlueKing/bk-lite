import { describe, expect, it } from 'vitest';

import { PORTAL_HOME_PATH } from '@/utils/route';
import type { MenuItem } from '@/types/index';
import {
  buildAppTopSideNavGroups,
  countVisibleAppSlots,
  findActiveApp,
  getAppStripOverflow,
  isConsoleChromeException,
  isDetailChromeContext,
  shouldHideConsoleChrome,
  shouldHideConsoleTopNav,
  resolveAppLandingHref,
  resolveAppNavigation,
  resolveEffectiveChromeLayout,
  resolveMenuNavHref,
  shouldStayOnCurrentAppPage,
  shouldOpenAppInNewTab,
  shouldShowAppTopSideNav,
  shouldShowClassicSegmentedNav,
  splitOverflowApps,
} from '../resolve';
import { normalizeConsoleChromeLayout } from '../storage';

const menu = (item: Partial<MenuItem> & Pick<MenuItem, 'name' | 'url'>): MenuItem => ({
  title: item.title || item.name,
  icon: '',
  operation: [],
  ...item,
});

const opspilotMenus: MenuItem[] = [
  menu({
    title: '工作台',
    url: '/opspilot/studio',
    name: 'bot_list',
    hasDetail: true,
    children: [
      menu({ title: '设置', url: '/opspilot/studio/detail/settings', name: 'bot_settings' }),
      menu({ title: '日志', url: '/opspilot/studio/detail/logInfo', name: 'bot_conversation_log' }),
    ],
  }),
  menu({
    title: '智能体',
    url: '/opspilot/skill',
    name: 'skill_list',
    hasDetail: true,
  }),
];

const jobMenus: MenuItem[] = [
  menu({ title: '首页', url: '/job/home', name: 'home' }),
  menu({
    title: '作业执行',
    url: '/job/execution',
    name: 'execution',
    children: [
      menu({ title: '快速执行', url: '/job/execution/quick-exec', name: 'quick_exec' }),
      menu({ title: '文件分发', url: '/job/execution/file-dist', name: 'file_dist' }),
      menu({ title: '创建定时任务', url: '/job/execution/cron-task/create', name: 'cron_task_create', isNotMenuItem: true }),
    ],
  }),
];

describe('console chrome layout resolve', () => {
  it('defaults unknown storage values to app-top', () => {
    expect(normalizeConsoleChromeLayout('app-top')).toBe('app-top');
    expect(normalizeConsoleChromeLayout('classic')).toBe('classic');
    expect(normalizeConsoleChromeLayout('side')).toBe('app-top');
    expect(normalizeConsoleChromeLayout(null)).toBe('app-top');
  });

  it('forces classic chrome on exception routes', () => {
    expect(isConsoleChromeException('/ops-console/home')).toBe(true);
    expect(isConsoleChromeException('/opspilot/studio/chat')).toBe(true);
    expect(isConsoleChromeException('/opspilot/skill/chat')).toBe(true);
    expect(isConsoleChromeException('/ops-analysis/share/abc')).toBe(true);
    expect(isConsoleChromeException('/ops-analysis/render/execution/7')).toBe(true);
    expect(isConsoleChromeException('/monitor/view/dashboard/1')).toBe(true);
    expect(isConsoleChromeException('/auth/signin')).toBe(true);
    expect(isConsoleChromeException('/no-permission')).toBe(true);
    expect(isConsoleChromeException('/cmdb/assetOverview')).toBe(false);
    expect(resolveEffectiveChromeLayout('app-top', '/ops-console')).toBe('classic');
    expect(resolveEffectiveChromeLayout('app-top', '/cmdb/assetOverview')).toBe('app-top');
  });

  it('keeps the global app side nav on detail pages so first-layer items stay reachable', () => {
    expect(isDetailChromeContext('/opspilot/studio', opspilotMenus)).toBe(false);
    expect(isDetailChromeContext('/opspilot/studio/detail/settings', opspilotMenus)).toBe(true);
    expect(shouldShowAppTopSideNav('app-top', '/opspilot/studio', opspilotMenus)).toBe(true);
    expect(shouldShowAppTopSideNav('app-top', '/opspilot/studio/detail/settings', opspilotMenus)).toBe(true);
    expect(shouldShowAppTopSideNav('classic', '/opspilot/studio', opspilotMenus)).toBe(false);
    expect(shouldShowAppTopSideNav('app-top', '/ops-console/home', opspilotMenus)).toBe(false);
    expect(shouldShowAppTopSideNav('app-top', '/no-permission', opspilotMenus)).toBe(false);
    expect(shouldShowAppTopSideNav('app-top', '/opspilot/studio/chat', opspilotMenus)).toBe(false);
    expect(shouldShowAppTopSideNav('app-top', '/opspilot/skill/chat', opspilotMenus)).toBe(false);
  });

  it('hides the console top nav on immersive OpsPilot chat pages', () => {
    expect(shouldHideConsoleTopNav('/opspilot/studio/chat')).toBe(true);
    expect(shouldHideConsoleTopNav('/opspilot/studio/chat/')).toBe(true);
    expect(shouldHideConsoleTopNav('/opspilot/skill/chat')).toBe(true);
    expect(shouldHideConsoleTopNav('/opspilot/memory/document')).toBe(true);
    expect(shouldHideConsoleTopNav('/opspilot/memory/detail/memories')).toBe(false);
    expect(shouldHideConsoleTopNav('/opspilot/studio')).toBe(false);
    expect(shouldHideConsoleTopNav('/opspilot/skill/detail/settings')).toBe(false);
    expect(shouldHideConsoleTopNav('/cmdb/assetOverview')).toBe(false);
  });

  it('hides the console top nav on ops-analysis share destinations but not in-product view', () => {
    expect(shouldHideConsoleTopNav('/ops-analysis/share/abc')).toBe(true);
    expect(shouldHideConsoleTopNav('/ops-analysis/share/continue')).toBe(true);
    expect(shouldHideConsoleTopNav('/ops-analysis/share/session/xyz')).toBe(true);
    expect(shouldHideConsoleTopNav('/ops-analysis/display/t/token')).toBe(true);
    expect(shouldHideConsoleTopNav('/ops-analysis/display/view')).toBe(true);
    expect(shouldHideConsoleTopNav('/ops-analysis/view')).toBe(false);
    expect(shouldHideConsoleTopNav('/ops-analysis/view/play/12')).toBe(false);
    expect(shouldHideConsoleTopNav('/ops-analysis/render/execution/7')).toBe(false);
    expect(shouldShowAppTopSideNav('app-top', '/ops-analysis/share/abc', opspilotMenus)).toBe(false);
  });

  it('hides console chrome for screen mode without changing path-only immersives', () => {
    expect(shouldHideConsoleChrome('/ops-analysis/view', false)).toBe(false);
    expect(shouldHideConsoleChrome('/ops-analysis/view', true)).toBe(true);
    expect(shouldHideConsoleChrome('/cmdb/assetOverview', true)).toBe(true);
    expect(shouldHideConsoleChrome('/ops-analysis/share/abc', false)).toBe(true);
    expect(shouldHideConsoleChrome('/opspilot/studio/chat', true)).toBe(true);
    expect(shouldHideConsoleTopNav('/ops-analysis/view')).toBe(false);
  });

  it('keeps first-layer items flat and leaves children to the original in-page side menu', () => {
    const groups = buildAppTopSideNavGroups(jobMenus, '/job/execution/quick-exec');
    expect(groups.map((group) => group.item.name)).toEqual(['home', 'execution']);
    expect(groups[0].children).toEqual([]);
    expect(groups[1].children).toEqual([]);
  });

  it('does not inline detail children under a hasDetail first-layer item', () => {
    const groups = buildAppTopSideNavGroups(opspilotMenus, '/opspilot/studio');
    expect(groups[0].children).toEqual([]);
    expect(groups[1].children).toEqual([]);
  });

  it('jumps container menus to the first leaf while keeping hasDetail list pages on themselves', () => {
    const logEvent = menu({
      title: '事件',
      url: '/log/event',
      name: 'event',
      children: [
        menu({ title: '告警', url: '/log/event/alert', name: 'alert' }),
        menu({ title: '策略', url: '/log/event/strategy', name: 'strategy' }),
      ],
    });
    const assetData = menu({
      title: '资产',
      url: '/cmdb/assetData',
      name: 'asset_data',
      hasDetail: true,
      children: [
        menu({ title: '详情', url: '/cmdb/assetData/detail/baseInfo', name: 'base' }),
      ],
    });
    expect(resolveMenuNavHref(logEvent)).toBe('/log/event/alert');
    expect(resolveMenuNavHref(assetData)).toBe('/cmdb/assetData');
    expect(resolveMenuNavHref(menu({ title: '搜索', url: '/log/search', name: 'search' }))).toBe('/log/search');
  });

  it('keeps classic segmented nav only when classic chrome is effective', () => {
    expect(shouldShowClassicSegmentedNav('classic', '/job/execution', jobMenus, true)).toBe(true);
    expect(shouldShowClassicSegmentedNav('app-top', '/job/execution', jobMenus, true)).toBe(false);
    expect(shouldShowClassicSegmentedNav('classic', '/job/execution', jobMenus, false)).toBe(false);
  });

  it('opens custom or cross-origin apps in a new tab and same-origin builtins in-page', () => {
    const origin = 'https://lite.example';
    expect(shouldOpenAppInNewTab({ url: '/cmdb', is_build_in: true }, origin)).toBe(false);
    expect(shouldOpenAppInNewTab({ url: 'https://lite.example/monitor', is_build_in: true }, origin)).toBe(false);
    expect(shouldOpenAppInNewTab({ url: 'https://mail.example/qmail', is_build_in: true }, origin)).toBe(true);
    expect(shouldOpenAppInNewTab({ url: '/custom', is_build_in: false }, origin)).toBe(true);
    expect(resolveAppNavigation({ url: 'https://lite.example/cmdb?x=1', is_build_in: true }, origin)).toEqual({
      mode: 'same-tab',
      href: '/cmdb?x=1',
    });
    expect(resolveAppNavigation({ url: 'https://mail.example/qmail', is_build_in: false }, origin)).toEqual({
      mode: 'new-tab',
      href: 'https://mail.example/qmail',
    });
  });

  it('lands same-origin app chips on the first real menu instead of a redirect stub', () => {
    const origin = 'https://lite.example';
    const menus: MenuItem[] = [
      menu({ title: '工作台', url: '/opspilot/studio', name: 'studio' }),
      menu({ title: '搜索', url: '/cmdb/assetSearch', name: 'search' }),
      menu({
        title: '视图',
        url: '/cmdb/assetOverview',
        name: 'asset_views',
        children: [
          menu({ title: '资产总览', url: '/cmdb/assetOverview', name: 'overview' }),
        ],
      }),
    ];
    expect(resolveAppLandingHref({ url: '/cmdb', is_build_in: true }, origin, menus)).toEqual({
      mode: 'same-tab',
      href: '/cmdb/assetSearch',
    });
    expect(resolveAppLandingHref({ url: '/cmdb/assetSearch', is_build_in: true }, origin, menus)).toEqual({
      mode: 'same-tab',
      href: '/cmdb/assetSearch',
    });
    expect(resolveAppLandingHref(
      { url: '/cmdb/assetSearch', is_build_in: true },
      origin,
      [menu({ title: '视图', url: '/cmdb/assetOverview', name: 'asset_views' })],
    )).toEqual({
      mode: 'same-tab',
      href: '/cmdb/assetOverview',
    });
    expect(resolveAppLandingHref(
      { url: '/rum/applications', is_build_in: true },
      origin,
      [menu({ title: '工作台', url: '/opspilot/studio', name: 'studio' })],
    )).toEqual({
      mode: 'same-tab',
      href: '/rum',
    });
    expect(resolveAppLandingHref(
      { url: '/ops-console/home', is_build_in: true },
      origin,
      [menu({ title: '搜索', url: '/cmdb/assetSearch', name: 'search' })],
    )).toEqual({
      mode: 'same-tab',
      href: '/ops-console',
    });
    expect(resolveAppLandingHref(
      { url: '/cmdb/assetSearch', is_build_in: true },
      origin,
      [],
    )).toEqual({
      mode: 'same-tab',
      href: '/cmdb',
    });
    expect(resolveAppLandingHref(
      { url: '/ops-console/home', is_build_in: true },
      origin,
      [],
    )).toEqual({
      mode: 'same-tab',
      href: '/ops-console',
    });
    expect(shouldStayOnCurrentAppPage(true, { mode: 'same-tab', href: '/cmdb/assetSearch' })).toBe(true);
    expect(shouldStayOnCurrentAppPage(false, { mode: 'same-tab', href: '/cmdb/assetSearch' })).toBe(false);
    expect(shouldStayOnCurrentAppPage(true, { mode: 'new-tab', href: 'https://mail.example' })).toBe(false);
  });

  it('uses a visible OpsPilot landing page or the portal when Studio is hidden', () => {
    const origin = 'https://lite.example';
    const studio = { ...opspilotMenus[0], isNotMenuItem: true };
    const skill = opspilotMenus[1];
    const wiki = menu({ name: 'wiki_list', url: '/opspilot/wiki' });
    const landing = (url: string, items: MenuItem[]) => resolveAppLandingHref({ url }, origin, items).href;

    expect(landing(skill.url, [studio, wiki, skill])).toBe(skill.url);
    expect(landing(studio.url, [studio, wiki])).toBe(wiki.url);
    expect(landing('/opspilot', [studio])).toBe(PORTAL_HOME_PATH);
    expect(landing(skill.url, [studio])).toBe(PORTAL_HOME_PATH);
    expect(landing(skill.url, [])).toBe('/opspilot');
  });

  it('lands 节点管理 on the cloud-region list instead of a hasDetail child', () => {
    const origin = 'https://lite.example';
    const menus: MenuItem[] = [
      menu({ title: '工作台', url: '/opspilot/studio', name: 'studio' }),
      menu({
        title: '云区域',
        url: '/node-manager/cloudregion',
        name: 'cloud_region_list',
        hasDetail: true,
        children: [
          menu({ title: '节点', url: '/node-manager/cloudregion/node', name: 'cloud_region_node' }),
          menu({ title: '环境', url: '/node-manager/cloudregion/environment', name: 'cloud_region_environment' }),
        ],
      }),
      menu({
        title: '组件库',
        url: '/node-manager/collector',
        name: 'collector_list',
        hasDetail: true,
      }),
    ];
    expect(resolveAppLandingHref(
      { url: '/node-manager', is_build_in: true },
      origin,
      menus,
    )).toEqual({
      mode: 'same-tab',
      href: '/node-manager/cloudregion',
    });
    expect(shouldStayOnCurrentAppPage(true, { mode: 'same-tab', href: '/node-manager/cloudregion' })).toBe(true);
  });

  it('picks the longest matching same-origin app as active', () => {
    const origin = 'https://lite.example';
    const apps = [
      { url: '/ops', name: 'ops' },
      { url: '/ops-analysis', name: 'ops-analysis' },
      { url: '/cmdb', name: 'cmdb' },
    ];
    expect(findActiveApp(apps, '/ops-analysis/view', origin)?.name).toBe('ops-analysis');
    expect(findActiveApp(apps, '/cmdb/assetData', origin)?.name).toBe('cmdb');
  });

  it('keeps an app active on sibling pages of its landing url', () => {
    const origin = 'https://lite.example';
    const apps = [
      { url: '/cmdb/assetSearch', name: 'cmdb' },
      { url: '/monitor/view', name: 'monitor' },
      { url: '/node-manager/cloudregion', name: 'node' },
    ];
    expect(findActiveApp(apps, '/cmdb/assetOverview', origin)?.name).toBe('cmdb');
    expect(findActiveApp(apps, '/cmdb/assetSearch', origin)?.name).toBe('cmdb');
    expect(findActiveApp(apps, '/node-manager/cloudregion', origin)?.name).toBe('node');
    expect(findActiveApp(apps, '/monitor/view', origin)?.name).toBe('monitor');
  });

  it('keeps the active app visible when splitting overflow', () => {
    const apps = [
      { url: '/a' },
      { url: '/b' },
      { url: '/c' },
      { url: '/d' },
    ];
    const split = splitOverflowApps(apps, 2, '/d');
    expect(split.visible.map((app) => app.url)).toEqual(['/a', '/d']);
    expect(split.overflow.map((app) => app.url)).toEqual(['/b', '/c']);
    expect(splitOverflowApps(apps, 8, '/d').overflow).toEqual([]);
    expect(countVisibleAppSlots(500, 3)).toBe(3);
    expect(countVisibleAppSlots(400, 3)).toBe(2);
    expect(countVisibleAppSlots(200, 8)).toBe(1);
  });

  it('detects which side of an app strip can still scroll', () => {
    expect(getAppStripOverflow(0, 0, 800)).toEqual({ left: false, right: false });
    expect(getAppStripOverflow(0, 400, 400)).toEqual({ left: false, right: false });
    expect(getAppStripOverflow(0, 400, 900)).toEqual({ left: false, right: true });
    expect(getAppStripOverflow(240, 400, 900)).toEqual({ left: true, right: true });
    expect(getAppStripOverflow(500, 400, 900)).toEqual({ left: true, right: false });
  });
});
