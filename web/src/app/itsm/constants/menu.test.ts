import { expect, it } from 'vitest';
import menu from './menu.json';

it.each(['zh', 'en'] as const)('%s 应用菜单仅显示保留的业务入口', locale => {
  const applications = menu[locale].find(item => item.name === 'knowledge');
  expect(applications?.children?.map(item => item.url)).toEqual([
    '/itsp/apps/knowledge',
    '/itsp/apps/duty',
    '/itsp/apps/change',
    '/itsp/apps/handover',
  ]);
});

it.each([
  ['zh', '满意度模板', '打印预览'],
  ['en', 'Satisfaction templates', 'Print preview'],
] as const)('%s 设置菜单提供满意度模板和打印预览', (locale, surveyTitle, printTitle) => {
  const settings = menu[locale].find(item => item.name === 'setting');
  const templateMenus = settings?.children?.filter(item => ['survey', 'print'].includes(item.name));

  expect(templateMenus).toEqual([
    { title: surveyTitle, url: '/itsp/settings/survey-templates', name: 'survey' },
    { title: printTitle, url: '/itsp/settings/print-templates', name: 'print' },
  ]);
});

it.each([
  ['zh', ['服务门户', '工单中心', '业务协作', '流程与服务', '表单与集成', '自动化与时效', '管理设置']],
  ['en', ['Service portal', 'Ticket center', 'Team operations', 'Workflows and services', 'Forms and integrations', 'Automation and SLA', 'Administration']],
] as const)('%s 先展示日常工作，再展示设计和管理工具', (locale, titles) => {
  expect(menu[locale].map(tab => tab.title)).toEqual(titles);
  expect(menu[locale].map(tab => tab.name)).toEqual(['portal', 'ticket', 'knowledge', 'workflow', 'form', 'rule', 'setting']);
});

it.each(['zh', 'en'] as const)('%s 跨权限分组使用目录，首个可访问入口为可见业务页', locale => {
  const cases = [
    ['knowledge', 'duty', '/itsp/apps/duty'],
    ['form', 'data', '/itsp/form/dictionaries'],
    ['rule', 'status_stage', '/itsp/rule/status'],
    ['setting', 'print', '/itsp/settings/print-templates'],
  ];
  for (const [groupName, permission, destination] of cases) {
    const group = menu[locale].find(item => item.name === groupName);
    expect(group).toBeDefined();
    expect(group).not.toHaveProperty('url');
    const firstAccessible = group?.children.find(child =>
      child.name === permission || ('isNotMenuItem' in child && child.isNotMenuItem)
    );
    expect(firstAccessible?.url).toBe(destination);
  }
});

it.each([
  ['zh', '流程设计', '服务管理'],
  ['en', 'Workflow design', 'Service management'],
] as const)('%s 流程与服务下先列出流程设计，再列出服务管理', (locale, workflowTitle, serviceTitle) => {
  const design = menu[locale].find(item => item.name === 'workflow');
  const visible = design?.children.filter(item => !('isNotMenuItem' in item && item.isNotMenuItem));
  expect(visible?.map(item => item.title)).toEqual([workflowTitle, serviceTitle]);
  expect(visible?.every(item => item.name === 'workflow')).toBe(true);
  expect(design?.url).toBe('/itsp/workflow');
  expect(visible?.[0]?.url).toBe('/itsp/workflow');
  expect(visible?.[1]?.url).toBe('/itsp/portal/services');
  expect(menu[locale].find(item => item.name === 'portal')?.children.some(item => item.url === '/itsp/portal/services')).toBe(false);
});

it.each(['zh', 'en'] as const)('%s 业务协作使用随导航状态变色的组织图标', locale => {
  expect(menu[locale].find(item => item.name === 'knowledge')?.icon).toBe('zuzhiguanli');
});
