import { describe, expect, it } from 'vitest';

import {
  findMatchedMenuPath,
  findSectionMenuChildren,
  getDeepestMatchedMenuItems,
  getFirstLayerSiblingMenuItems,
  isImmersiveDesignerPath,
  isMenuPathMatch,
  isPathCoveredByMenus,
  resolveMenuIcon,
  resolveSegmentedSelectedUrl,
  shouldRenderSecondLayerMenu,
} from '../menuHelpers';
import type { MenuItem } from '@/types/index';

const menu = (item: Partial<MenuItem> & Pick<MenuItem, 'name' | 'url'>): MenuItem => ({
  title: '',
  icon: '',
  operation: [],
  ...item,
});

/** Target APM directoryized menu tree. */
const apmMenus: MenuItem[] = [
  menu({ title: '首页', url: '/apm/home', name: 'home', icon: 'home' }),
  menu({
    title: '服务',
    url: '/apm/services',
    name: 'services',
    icon: 'daohang-yunyingfenxishi',
    children: [
      menu({ title: '服务', url: '/apm/services', name: 'services', icon: 'daohang-yunyingfenxishi' }),
      menu({ title: '服务拓扑', url: '/apm/services/topology', name: 'services', icon: 'guanlian' }),
      menu({ title: 'SLO', url: '/apm/services/slo', name: 'services', icon: 'mulu' }),
    ],
  }),
  menu({
    title: '探索',
    url: '/apm/explore/traces',
    name: 'traces',
    icon: 'search-f',
    children: [
      menu({ title: '调用链', url: '/apm/explore/traces', name: 'traces', icon: 'search-f' }),
      menu({ title: '端点', url: '/apm/explore/endpoints', name: 'endpoints', icon: 'rizhi' }),
      menu({ title: '错误', url: '/apm/explore/errors', name: 'errors', icon: 'weiwangguanicon-defuben-' }),
    ],
  }),
  menu({
    title: '事件',
    url: '/apm/events/alerts',
    name: 'Alert',
    icon: 'weiwangguanicon-defuben-',
    children: [
      menu({ title: '告警', url: '/apm/events/alerts', name: 'events', icon: 'weiwangguanicon-defuben-' }),
      menu({ title: '策略', url: '/apm/events/policies', name: 'policies', icon: 'shezhi' }),
    ],
  }),
  menu({
    title: '集成',
    url: '/apm/integration/add',
    name: 'Integration',
    icon: 'zichan-quanbushebei',
    children: [
      menu({ title: '添加接入', url: '/apm/integration/add', name: 'integration_add', icon: 'settings-fill' }),
      menu({ title: '接入实例', url: '/apm/integration/instances', name: 'integration_instances', icon: 'caijiqi' }),
      menu({ title: '应用管理', url: '/apm/integration/applications', name: 'applications', icon: 'mulu' }),
      menu({ url: '/apm/integration', name: 'integration_add', isNotMenuItem: true }),
    ],
  }),
];

const jobExecutionMenus: MenuItem[] = [
  menu({
    title: '作业执行',
    url: '/job/execution',
    name: 'execution',
    children: [
      menu({ title: '快速执行', url: '/job/execution/quick-exec', name: 'quick_exec' }),
      menu({ title: '文件分发', url: '/job/execution/file-dist', name: 'file_dist' }),
      menu({ title: '定时任务', url: '/job/execution/cron-task', name: 'cron_task' }),
      menu({ title: '作业记录', url: '/job/execution/job-record', name: 'job_record' }),
    ],
  }),
];

const cmdbAutoDiscoveryMenus: MenuItem[] = [
  menu({
    title: '管理',
    url: '/cmdb/assetManage',
    name: 'manage',
    children: [
      menu({
        title: '自动发现',
        url: '/cmdb/assetManage/autoDiscovery',
        name: 'autoDiscovery',
        children: [
          menu({ title: '采集', url: '/cmdb/assetManage/autoDiscovery/collection', name: 'collection' }),
          menu({ title: '特征库', url: '/cmdb/assetManage/autoDiscovery/featureLibrary/soid', name: 'soid' }),
          menu({
            title: '端口指纹',
            url: '/cmdb/assetManage/autoDiscovery/featureLibrary/port',
            name: 'soid',
            isNotMenuItem: true,
          }),
          menu({
            title: '进程指纹',
            url: '/cmdb/assetManage/autoDiscovery/featureLibrary/process',
            name: 'soid',
            isNotMenuItem: true,
          }),
          menu({ title: '采集工具', url: '/cmdb/assetManage/autoDiscovery/featureLibrary/collectionTool', name: 'tool' }),
        ],
      }),
    ],
  }),
];

describe('isPathCoveredByMenus', () => {
  it('treats an app landing as covered when menus only list deeper leaves', () => {
    const logMenus: MenuItem[] = [
      menu({
        title: '检索',
        url: '/log/search',
        name: 'search',
      }),
      menu({
        title: '事件',
        url: '/log/event',
        name: 'event',
        children: [
          menu({ title: '告警', url: '/log/event/alert', name: 'alert' }),
        ],
      }),
    ];

    expect(isPathCoveredByMenus('/log', logMenus)).toBe(true);
    expect(isPathCoveredByMenus('/log/search', logMenus)).toBe(true);
    expect(isPathCoveredByMenus('/log/event/alert', logMenus)).toBe(true);
    expect(isPathCoveredByMenus('/monitor', logMenus)).toBe(false);
  });
});

describe('isMenuPathMatch', () => {
  it('matches exact and descendant paths on segment boundary', () => {
    expect(isMenuPathMatch('/apm/home', '/apm/home')).toBe(true);
    expect(isMenuPathMatch('/apm/services', '/apm/services')).toBe(true);
    expect(isMenuPathMatch('/apm/services', '/apm/services/topology')).toBe(true);
    expect(isMenuPathMatch('/apm/home', '/apm/services')).toBe(false);
  });

  it('does not match unrelated siblings by raw string prefix alone', () => {
    expect(isMenuPathMatch('/apm/services', '/apm/home')).toBe(false);
    expect(isMenuPathMatch('/apm/service', '/apm/services')).toBe(false);
  });
});

describe('findMatchedMenuPath', () => {
  it('prefers /apm/services over /apm/home for service pages', () => {
    const matched = findMatchedMenuPath(apmMenus, '/apm/services');
    expect(matched?.[0]?.title).toBe('服务');
    expect(matched?.[0]?.url).toBe('/apm/services');
  });

  it('keeps home active on /apm/home', () => {
    const matched = findMatchedMenuPath(apmMenus, '/apm/home');
    expect(matched?.[0]?.title).toBe('首页');
    expect(matched?.[0]?.url).toBe('/apm/home');
  });

  it('matches service detail under services top-level item', () => {
    const matched = findMatchedMenuPath(apmMenus, '/apm/services/svc-1');
    expect(matched?.[0]?.url).toBe('/apm/services');
  });

  it('matches nested topology under services', () => {
    const matched = findMatchedMenuPath(apmMenus, '/apm/services/topology');
    expect(matched?.[0]?.url).toBe('/apm/services');
    expect(matched?.some((item) => item.url === '/apm/services/topology')).toBe(true);
  });

  it('matches explore endpoints under explore first-layer', () => {
    const matched = findMatchedMenuPath(apmMenus, '/apm/explore/endpoints');
    expect(matched?.[0]?.url).toBe('/apm/explore/traces');
    expect(matched?.some((item) => item.url === '/apm/explore/endpoints')).toBe(true);
  });

  it('prefers integration over home for integration pages', () => {
    const matched = findMatchedMenuPath(apmMenus, '/apm/integration/add');
    expect(matched?.[0]?.title).toBe('集成');
    expect(matched?.[0]?.url).toBe('/apm/integration/add');
  });
});

describe('getFirstLayerSiblingMenuItems', () => {
  it('returns integration secondary items', () => {
    const siblings = getFirstLayerSiblingMenuItems(apmMenus, '/apm/integration/add')
      .filter((item) => !item.isNotMenuItem)
      .map((item) => item.title);
    expect(siblings).toEqual(['添加接入', '接入实例', '应用管理']);
  });

  it('returns services secondary items for nested topology', () => {
    const siblings = getFirstLayerSiblingMenuItems(apmMenus, '/apm/services/topology')
      .filter((item) => !item.isNotMenuItem)
      .map((item) => item.title);
    expect(siblings).toEqual(['服务', '服务拓扑', 'SLO']);
  });

  it('returns explore secondary items for endpoints', () => {
    const siblings = getFirstLayerSiblingMenuItems(apmMenus, '/apm/explore/endpoints')
      .filter((item) => !item.isNotMenuItem)
      .map((item) => item.title);
    expect(siblings).toEqual(['调用链', '端点', '错误']);
  });

  it('returns event secondary items for policies', () => {
    const siblings = getFirstLayerSiblingMenuItems(apmMenus, '/apm/events/policies')
      .filter((item) => !item.isNotMenuItem)
      .map((item) => item.title);
    expect(siblings).toEqual(['告警', '策略']);
  });
});

describe('getDeepestMatchedMenuItems', () => {
  it('falls back to siblings when the deepest match is a leaf (job)', () => {
    const items = getDeepestMatchedMenuItems(jobExecutionMenus, '/job/execution/quick-exec')
      .map((item) => item.title);
    expect(items).toEqual(['快速执行', '文件分发', '定时任务', '作业记录']);
  });

  it('falls back to siblings when the deepest match is a leaf (cmdb auto-discovery)', () => {
    const items = getDeepestMatchedMenuItems(
      cmdbAutoDiscoveryMenus,
      '/cmdb/assetManage/autoDiscovery/collection',
    ).map((item) => item.title);
    expect(items).toEqual(['采集', '特征库', '采集工具']);
  });

  it('keeps the port fingerprint tab off the auto-discovery sidebar', () => {
    const items = getDeepestMatchedMenuItems(
      cmdbAutoDiscoveryMenus,
      '/cmdb/assetManage/autoDiscovery/featureLibrary/port',
    ).map((item) => item.title);
    expect(items).toEqual(['采集', '特征库', '采集工具']);
  });

  it('keeps the process fingerprint tab off the auto-discovery sidebar', () => {
    const items = getDeepestMatchedMenuItems(
      cmdbAutoDiscoveryMenus,
      '/cmdb/assetManage/autoDiscovery/featureLibrary/process',
    ).map((item) => item.title);
    expect(items).toEqual(['采集', '特征库', '采集工具']);
  });

  it('returns children when the deepest match still has children', () => {
    const items = getDeepestMatchedMenuItems(apmMenus, '/apm/services')
      .filter((item) => !item.isNotMenuItem)
      .map((item) => item.title);
    expect(items).toEqual(['服务', '服务拓扑', 'SLO']);
  });
});

const skillMenus: MenuItem[] = [
  menu({
    title: '智能体',
    url: '/opspilot/skill',
    name: 'skill_list',
    hasDetail: true,
    children: [
      menu({
        title: '设置',
        url: '/opspilot/skill/detail/settings',
        icon: 'shezhi',
        name: 'skill_setting',
      }),
      menu({
        title: '调用日志',
        url: '/opspilot/skill/detail/invocationLogs',
        icon: 'talk-line',
        name: 'skill_invocation_logs',
      }),
      menu({
        title: '对话',
        url: '/opspilot/skill/chat',
        name: 'skill_chat',
        isNotMenuItem: true,
      }),
    ],
  }),
];

describe('getDeepestMatchedMenuItems', () => {
  it('falls back to parent siblings when current page is a leaf (opspilot skill)', () => {
    const items = getDeepestMatchedMenuItems(
      skillMenus,
      '/opspilot/skill/detail/settings'
    ).map((item) => item.title);
    expect(items).toEqual(['设置', '调用日志']);
  });

  it('still prefers deeper APM routes over app-root /apm when resolving secondary items', () => {
    const items = getDeepestMatchedMenuItems(apmMenus, '/apm/integration/add').map(
      (item) => item.title
    );
    expect(items).toEqual(['添加接入', '接入实例', '应用管理']);
  });

  it('returns empty on app-root leaf without siblings (APM home)', () => {
    expect(getDeepestMatchedMenuItems(apmMenus, '/apm')).toEqual([]);
  });
});

describe('resolveMenuIcon', () => {
  it('uses the line-style knowledge icon for wiki_list instead of the colored card glyph', () => {
    expect(resolveMenuIcon(menu({ name: 'wiki_list', url: '/opspilot/wiki', icon: 'zhishiku' }))).toBe('zhishiku1');
    expect(resolveMenuIcon(menu({ name: 'bot_list', url: '/opspilot/studio', icon: 'jiqiren2' }))).toBe('jiqiren2');
  });
});

describe('integration center second-layer tabs', () => {
  const patchedCenter: MenuItem[] = [
    menu({
      title: '集成中心',
      url: '/system-manager/integration-center',
      name: 'integration_center',
      children: [
        menu({
          title: '集成详情',
          url: '/system-manager/integration-center/detail',
          name: 'integration_detail',
          isNotMenuItem: true,
        }),
        menu({
          title: '集成实例',
          url: '/system-manager/integration-center',
          name: 'integration_instances',
          withParentPermission: true,
        }),
        menu({
          title: '集成类型',
          url: '/system-manager/integration-center/provider-packs',
          name: 'provider_packs',
          withParentPermission: true,
        }),
      ],
    }),
  ];

  it('exposes instance and pack tabs as first-layer siblings', () => {
    const tabs = getFirstLayerSiblingMenuItems(
      patchedCenter,
      '/system-manager/integration-center',
    ).filter((item) => !item.isNotMenuItem);
    expect(tabs.map((item) => item.name)).toEqual(['integration_instances', 'provider_packs']);
  });
});

describe('findSectionMenuChildren', () => {
  const application = menu({
    title: '应用管理',
    url: '/system-manager/application',
    name: 'application_list',
    hasDetail: true,
    children: [
      menu({ title: '角色', url: '/system-manager/application/manage/role', name: 'application_role' }),
      menu({ title: '数据权限', url: '/system-manager/application/manage/data', name: 'data_permission' }),
      menu({
        title: '自定义菜单',
        url: '/system-manager/application/manage/menu',
        name: 'custom_menu',
        children: [
          menu({
            title: '菜单配置',
            url: '/system-manager/application/manage/menu/config',
            name: 'menu_config',
            isNotMenuItem: true,
          }),
        ],
      }),
    ],
  });

  it('keeps the section sidebar when the page is nested under a directory', () => {
    const menus = [
      menu({
        title: '新目录',
        url: '',
        name: 'folder',
        isDirectory: true,
        children: [application],
      }),
    ];
    const names = findSectionMenuChildren(menus, '/system-manager/application/manage/role').map((item) => item.name);
    expect(names).toEqual(['application_role', 'data_permission', 'custom_menu']);
  });

  it('keeps the asset tabs when a directory borrows an earlier page url', () => {
    const asset = menu({
      title: '资产',
      url: '/cmdb/assetData',
      name: 'asset_info',
      children: [
        menu({ title: '基础信息', url: '/cmdb/assetData/detail/baseInfo', name: 'asset_basic_information' }),
        menu({ title: '资源详情', url: '/cmdb/assetData/detail/k8sResources', name: 'asset_k8s_resources' }),
      ],
    });
    const names = findSectionMenuChildren(
      [
        menu({
          title: '新目录',
          url: '/cmdb/assetSearch',
          name: 'folder',
          isDirectory: true,
          children: [
            menu({ title: '搜索', url: '/cmdb/assetSearch', name: 'search' }),
            asset,
          ],
        }),
      ],
      '/cmdb/assetData/detail/baseInfo',
    ).map((item) => item.name);
    expect(names).toEqual(['asset_basic_information', 'asset_k8s_resources']);
  });

  it('keeps the same sidebar on a hidden child when the page is top-level', () => {
    const names = findSectionMenuChildren(
      [application],
      '/system-manager/application/manage/menu/config',
    ).map((item) => item.name);
    expect(names).toEqual(['application_role', 'data_permission', 'custom_menu']);
  });
});

it('表单设计页不套二级页签，列表页仍然保留', () => {
  const menus = [menu({
    name: 'form',
    url: '',
    children: [
      menu({ url: '/itsp/form', name: 'form' }),
      menu({ url: '/itsp/form/dictionaries', name: 'data' }),
    ],
  })];
  expect(isImmersiveDesignerPath('/itsp/form/designer/7')).toBe(true);
  expect(isImmersiveDesignerPath('/itsp/form/designer/7/')).toBe(true);
  expect(isImmersiveDesignerPath('/itsp/workflow/designer/8')).toBe(true);
  expect(isImmersiveDesignerPath('/itsp/workflow')).toBe(false);
  expect(isImmersiveDesignerPath('/itsp/form')).toBe(false);
  expect(shouldRenderSecondLayerMenu('/itsp/form/designer/7', menus)).toBe(false);
  expect(shouldRenderSecondLayerMenu('/itsp/form', menus)).toBe(true);
});

it('ITSM 详情选中最近的列表页签，避免短前缀抢占', () => {
  const items = [menu({url:'/itsp/form',name:'form'}), menu({url:'/itsp/form/tables',name:'data'}), menu({url:'/itsp/form/integrations',name:'data'})];
  expect(resolveSegmentedSelectedUrl('/itsp/form/tables/3', items)).toBe('/itsp/form/tables');
  expect(resolveSegmentedSelectedUrl('/itsp/form/integrations/13/configure', items)).toBe('/itsp/form/integrations');
  expect(resolveSegmentedSelectedUrl('/itsp/form/tables-extra', items)).toBe('/itsp/form');
});
